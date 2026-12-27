"""Apify transport for known Carrefour Egypt products.

Uses blackfalcondata/carrefour-maf-scraper against Carrefour Egypt directly. Existing
Carrefour SKUs start with the same numeric product ID used by carrefouregypt.com, so
this source can refresh prices and stock without replacing product identities. Stable
fields missing from listing responses are preserved from existing database rows. New
source products use their stable numeric ID with an empty barcode suffix; the Actor's
`gtin` field is only that product ID, not a real barcode.
"""

import asyncio
import hashlib
import logging
import os
import re
from collections import Counter
from typing import Any

import httpx

from talabat_apify import barcode, in_stock

log = logging.getLogger("carrefour.apify")

API_BASE = "https://api.apify.com/v2"
ACTOR_ID = "blackfalcondata~carrefour-maf-scraper"
CATEGORY_URL_BASE = "https://www.carrefouregypt.com/mafegy/en/c/"
POLL_INTERVAL = 15
RUN_TIMEOUT = 60 * 60
FULL_CATALOGUE = 100_000
MAX_CATEGORY_RETRIES = 3
RECOVERY_BATCH_SIZE = 20
INCREMENTAL_BATCH_SIZE = 40
STATE_KEY = "angryshopper-carrefour-mafegy-v1"
BASELINE_LOG_MESSAGE = "No prior state found — first run for these settings."
STATE_LOG_MARKERS = (BASELINE_LOG_MESSAGE, "Loaded prior state:", "Incremental complete ")
# Small roots plus subcategories of larger roots. The provider silently truncates
# categories above roughly 500 results, so querying only the nine roots loses most
# of the store. Keep parents and their children out of the same list to avoid paying
# for duplicate listing rows.
ROOT_CATEGORY_IDS = [
    "FEGY1000000",   # Baby Products
    "FEGY1100000",   # Pet Supplies
    "FEGY1200000",   # Bio & Organic Food
    # Beverages
    "FEGY1510000", "FEGY1520000", "FEGY1530000", "FEGY1540000",
    "FEGY1550000", "FEGY1560000", "FEGY1570000",
    # Fresh Food: complete parent groups, all below the provider's result cap
    "FEGY1610000", "FEGY1620000",
    "FEGY1630100", "FEGY1630200", "FEGY1630300", "FEGY1630400",
    "FEGY1630500", "FEGY1630600", "FEGY1630700",
    "FEGY1640000", "FEGY1650000", "FEGY1660000", "FEGY1670000",
    # Food Cupboard: Biscuits (666) is split; Cereal and Chips are complete
    "FEGY1710100", "FEGY1710200", "FEGY1710300", "FEGY1710400",
    "FEGY1710500", "FEGY1710600", "FEGY1710700", "FEGY1720000", "FEGY1730000",
    # Spreads, breakfast staples, rice, pasta and baking
    "FEGY1700101", "FEGY1700102", "FEGY1700201", "FEGY1700300",
    "FEGY1701200", "FEGY1701220", "FEGY1701240", "FEGY1701322",
    "FEGY1701325", "FEGY1701351", "FEGY1701354", "FEGY1701360",
    # Chocolate & Candy (656) is split; Condiments (237) is complete
    "FEGY1740100", "FEGY1740200", "FEGY1740300", "FEGY1740400", "FEGY1750000",
    # Cooking Ingredients (719) is split into all five child groups
    "FEGY1760100", "FEGY1760300", "FEGY1760400", "FEGY1760500", "FEGY1760600",
    "FEGY6000000",   # Frozen Food
    # Beauty & Personal Care; Hair Care (675) is split into all five child groups
    "NFEGY2010000", "NFEGY2011000", "NFEGY2020000",
    "NFEGY2030100", "NFEGY2030200", "NFEGY2030300", "NFEGY2030400", "NFEGY2030500",
    "NFEGY2040000", "NFEGY2050000", "NFEGY2070000", "NFEGY2080000",
    "NFEGY2090000", "NFEGY2100000", "NFEGY2110000",
    # Cleaning & Household; Cleaning Supplies (633) is split completely
    "NFEGY3010000",
    "NFEGY3020100", "NFEGY3020150", "NFEGY3020200", "NFEGY3020300",
    "NFEGY3020400", "NFEGY3020500", "NFEGY3020800", "NFEGY3021000",
    "NFEGY3021100", "NFEGY3021200", "NFEGY3021315", "NFEGY3021316", "NFEGY3021318",
    "NFEGY3030000", "NFEGY3040000", "NFEGY3060000", "NFEGY3070000",
    "NFEGY3080000", "NFEGY3090000", "NFEGY3100000",
]


def actor_input(
    max_products: int | None = None,
    category_ids: list[str] | None = None,
    *,
    incremental: bool | None = None,
    state_key: str = STATE_KEY,
) -> dict[str, Any]:
    payload = {
        # Direct category URLs work for subcategories where the Actor's rayonIds
        # route returns CAR-2010 (for example FEGY1630200, Cheese & Labneh).
        "categoryUrls": [
            CATEGORY_URL_BASE + category_id for category_id in (category_ids or ROOT_CATEGORY_IDS)
        ],
        "market": "mafegy",
        "language": "en",
        "maxResults": max_products or 50_000,
        "includeDetails": False,
        "compact": True,
        "proxy": {"useApifyProxy": True},
    }
    # Recovery runs must not advance the full catalogue's incremental state: doing so
    # would make products outside the retried subset look expired to the provider.
    if incremental is None:
        incremental = max_products is None and category_ids is None
    if incremental:
        payload.update({
            "incrementalMode": True,
            "stateKey": state_key,
            # Expired rows are needed to delist products; unchanged rows are carried
            # forward from our database instead of being purchased again.
            "emitUnchanged": False,
            "emitExpired": True,
        })
    return payload


def failed_categories(log_text: str, category_ids: list[str]) -> list[str]:
    """Map provider CAR-2010 errors back to the category being searched."""
    index = -1
    failed: set[int] = set()
    for line in log_text.splitlines():
        if 'Searching ""' in line:
            index += 1
        elif "ERROR" in line and 0 <= index < len(category_ids):
            failed.add(index)
    return [category_id for i, category_id in enumerate(category_ids) if i in failed]


async def wait_for_run(client: httpx.AsyncClient, run: dict[str, Any]) -> dict[str, Any]:
    waited = 0
    while run.get("status") not in {"SUCCEEDED", "FAILED", "ABORTING", "ABORTED", "TIMED-OUT"}:
        if waited >= RUN_TIMEOUT:
            raise RuntimeError(f"Apify MAF run {run['id']} did not finish within {RUN_TIMEOUT // 60} minutes")
        await asyncio.sleep(POLL_INTERVAL)
        waited += POLL_INTERVAL
        response = await client.get(f"/actor-runs/{run['id']}")
        response.raise_for_status()
        run = response.json()["data"]
        log.info("[CARREFOUR] Apify MAF run %s is %s", run["id"], run.get("status"))
    if run.get("status") != "SUCCEEDED":
        detail = run.get("statusMessage") or run.get("status")
        raise RuntimeError(f"Apify MAF run {run['id']} failed: {detail}")
    return run


async def run_output(
    client: httpx.AsyncClient, run: dict[str, Any], category_ids: list[str]
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    run = await wait_for_run(client, run)
    response = await client.get(
        f"/datasets/{run['defaultDatasetId']}/items",
        params={"format": "json", "clean": "true", "limit": FULL_CATALOGUE},
    )
    response.raise_for_status()
    rows = response.json()
    response = await client.get(f"/actor-runs/{run['id']}/log")
    response.raise_for_status()
    failed = failed_categories(response.text, category_ids)
    run["_baseline"] = BASELINE_LOG_MESSAGE in response.text
    run["_incremental"] = any(marker in response.text for marker in STATE_LOG_MARKERS)
    if run["_incremental"]:
        # What the provider billed us for, and its own summary: without these a run that
        # never reports an expired product looks the same as one where nothing expired.
        kinds = Counter(str(row.get("changeType") or "none").upper() for row in rows)
        log.info("[CARREFOUR] Apify MAF run %s rows by change type: %s", run["id"],
                 ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items())) or "no rows")
        for line in response.text.splitlines():
            if any(marker in line for marker in STATE_LOG_MARKERS):
                log.info("[CARREFOUR] provider: %s", line.strip()[:300])
        if kinds["NONE"]:
            log.warning("[CARREFOUR] %d incremental rows have no changeType; expired products among "
                        "them would be read as still listed", kinds["NONE"])
    return run, rows, failed


def listing_id(product_id: str) -> str:
    """The provider's `listingId`, the only identifier on its EXPIRED rows."""
    return hashlib.sha256(f"carrefour-maf:{product_id}".encode()).hexdigest()


def is_expired(row: dict[str, Any]) -> bool:
    return str(row.get("changeType") or "").upper() == "EXPIRED"


def merge_rows(
    rows_by_id: dict[str, dict[str, Any]], rows: list[dict[str, Any]], *, chronological: bool = False,
) -> None:
    """Add rows keyed by listing ID. EXPIRED rows have no product ID or other details.

    Within one crawl a listed row beats an expired one: the product moved to another batch's
    category, or its category failed and was recovered. Replayed runs span several crawls,
    so there (`chronological`) the later row wins.
    """
    for row in rows:
        product_id = str(row.get("productId") or row.get("sku") or "")
        key = listing_id(product_id) if product_id else str(row.get("listingId") or "")
        if not key or (key in rows_by_id and is_expired(row) and not chronological):
            continue
        rows_by_id[key] = row


def current_product_id(old: dict[str, Any]) -> str:
    """Carrefour's present ID for a stored product: its URL's, since the storefront ID can change
    while we keep the SKU; the SKU's prefix for rows without a Carrefour URL."""
    match = re.search(r"carrefouregypt\.com/.*/p/(\d+)", old.get("url") or "")
    return match.group(1) if match else old["sku"].split("_", 1)[0]


async def recover_failed_categories(
    client: httpx.AsyncClient,
    failed: list[str],
    rows_by_id: dict[str, dict[str, Any]],
    spent: float,
    max_cost: float,
) -> float:
    """Recover only one batch's failures without advancing incremental state."""
    pending = failed
    while pending:
        retry_ids = pending[:RECOVERY_BATCH_SIZE]
        pending = pending[RECOVERY_BATCH_SIZE:]
        for attempt in range(1, MAX_CATEGORY_RETRIES + 1):
            remaining = max_cost - spent
            if remaining <= 0:
                raise RuntimeError("Apify MAF cost cap reached before failed categories could be retried")
            log.warning(
                "[CARREFOUR] Retrying %d failed categories (attempt %d/%d): %s",
                len(retry_ids), attempt, MAX_CATEGORY_RETRIES, ", ".join(retry_ids),
            )
            await asyncio.sleep(min(30 * attempt, 60))
            response = await client.post(
                f"/acts/{ACTOR_ID}/runs",
                params={"maxTotalChargeUsd": remaining},
                json=actor_input(category_ids=retry_ids, incremental=False),
            )
            response.raise_for_status()
            retry_run = response.json()["data"]
            retry_run, retry_rows, failed = await run_output(client, retry_run, retry_ids)
            spent += float(retry_run.get("usageTotalUsd") or 0)
            merge_rows(rows_by_id, retry_rows)
            if not failed:
                break
            retry_ids = failed
        if failed:
            raise RuntimeError(
                f"Apify MAF categories still failed after {MAX_CATEGORY_RETRIES} retries: {', '.join(failed)}"
            )
    return spent


def title_key(value: Any) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).split())


def parse_item(item: dict[str, Any], old: dict[str, Any]) -> dict[str, Any] | None:
    try:
        price = float(item["price"])
        original = float(item.get("regularPrice") or item.get("regular_price") or price)
    except (KeyError, TypeError, ValueError):
        return None
    title = str(item.get("title") or item.get("name") or old.get("title") or "").strip()
    if price <= 0 or not title:
        return None
    stock_value = item.get("available", item.get("in_stock"))
    return {
        "sku": old["sku"],
        "barcode": barcode(item.get("barcode")) or old.get("barcode"),
        "title": title,
        "brand": item.get("brand") or old.get("brand"),
        "category": item.get("category") or old.get("category") or "",
        "subcategory": item.get("subcategory") or item.get("categoryName") or old.get("subcategory") or "",
        "url": item.get("canonical_url") or item.get("url") or old.get("url") or "",
        "image_url": item.get("main_image") or item.get("imageUrl") or old.get("image_url"),
        "price": round(price, 2),
        "original_price": round(max(original, price), 2),
        "in_stock": old.get("in_stock", True) if stock_value is None else in_stock(stock_value),
    }


async def fetch_all(
    known_products: list[dict[str, Any]],
    *,
    max_products: int | None = None,
    max_cost: float = 30,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Refresh existing identities and add genuinely new source products safely."""
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        raise RuntimeError("APIFY_TOKEN is required for --source apify-maf")
    if max_cost <= 0:
        raise ValueError("max_cost must be positive")

    known_by_id: dict[str, dict[str, Any]] = {}
    for row in known_products:
        product_id = row["sku"].split("_", 1)[0]
        if product_id.isdigit():
            known_by_id.setdefault(product_id, row)
    if not known_by_id:
        raise RuntimeError("no existing Carrefour product IDs are available to refresh")
    known_by_listing = {listing_id(current_product_id(row)): row for row in known_by_id.values()}
    known_by_title: dict[str, list[dict[str, Any]]] = {}
    for row in known_products:
        if key := title_key(row.get("title")):
            known_by_title.setdefault(key, []).append(row)

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "AngryShopper/1.0 (+https://theangryshopper.com)",
    }
    timeout = httpx.Timeout(120, connect=30)
    async with httpx.AsyncClient(
        base_url=API_BASE, headers=headers, timeout=timeout, transport=transport
    ) as client:
        resume_run_ids = [
            run_id.strip() for run_id in os.environ.get("APIFY_RUN_ID", "").split(",") if run_id.strip()
        ]
        incremental = not resume_run_ids and max_products is None
        rows_by_id: dict[str, dict[str, Any]] = {}
        batch_baselines: list[bool] = []
        spent = 0
        run: dict[str, Any] = {}

        if resume_run_ids:
            # Explicit IDs may supply a legacy full snapshot plus recoveries, or
            # incremental batch datasets being replayed for a production write.
            # Log markers distinguish them without guessing from delta row counts.
            response = await client.get(f"/actor-runs/{resume_run_ids[0]}")
            response.raise_for_status()
            run = response.json()["data"]
            log.info("[CARREFOUR] Reconnecting to Apify MAF run %s", run["id"])
            run, rows, failed = await run_output(client, run, ROOT_CATEGORY_IDS)
            incremental = bool(run.get("_incremental"))
            if incremental:
                batch_baselines.append(bool(run.get("_baseline")))
            spent += float(run.get("usageTotalUsd") or 0)
            merge_rows(rows_by_id, rows, chronological=True)
            for extra_run_id in resume_run_ids[1:]:
                response = await client.get(f"/actor-runs/{extra_run_id}")
                response.raise_for_status()
                extra_run = response.json()["data"]
                extra_run, extra_rows, _ = await run_output(client, extra_run, [])
                if incremental and extra_run.get("_incremental"):
                    batch_baselines.append(bool(extra_run.get("_baseline")))
                spent += float(extra_run.get("usageTotalUsd") or 0)
                merge_rows(rows_by_id, extra_rows, chronological=True)
            if len(resume_run_ids) > 1:
                failed = []
            spent = await recover_failed_categories(client, failed, rows_by_id, spent, max_cost)
        else:
            # A large single Actor run loses its later categories to repeated CAR-2010
            # errors. Independent batches stay below that threshold and persist separate
            # incremental states, so a later delta never forgets successful categories.
            category_batches = (
                [ROOT_CATEGORY_IDS] if max_products is not None else [
                    ROOT_CATEGORY_IDS[start:start + INCREMENTAL_BATCH_SIZE]
                    for start in range(0, len(ROOT_CATEGORY_IDS), INCREMENTAL_BATCH_SIZE)
                ]
            )
            for batch_number, category_ids in enumerate(category_batches, start=1):
                remaining = max_cost - spent
                if remaining <= 0:
                    raise RuntimeError("Apify MAF cost cap reached before all catalogue batches completed")
                payload = actor_input(max_products) if max_products is not None else actor_input(
                    category_ids=category_ids,
                    incremental=True,
                    state_key=f"{STATE_KEY}-batch-{batch_number}",
                )
                response = await client.post(
                    f"/acts/{ACTOR_ID}/runs",
                    params={"maxTotalChargeUsd": remaining},
                    json=payload,
                )
                response.raise_for_status()
                run = response.json()["data"]
                log.info(
                    "[CARREFOUR] Apify MAF batch %d/%d run %s started "
                    "(%d categories, remaining cost cap $%.2f)",
                    batch_number, len(category_batches), run["id"], len(category_ids), remaining,
                )
                run, rows, failed = await run_output(client, run, category_ids)
                spent += float(run.get("usageTotalUsd") or 0)
                merge_rows(rows_by_id, rows)
                if incremental:
                    batch_baselines.append(bool(run.get("_baseline")))
                spent = await recover_failed_categories(client, failed, rows_by_id, spent, max_cost)

        rows = list(rows_by_id.values())
        log.info("[CARREFOUR] Apify MAF total spend across batches and retries: $%.4f", spent)

    products: dict[str, dict[str, Any]] = {}
    returned_ids: set[str] = set()
    deferred: list[tuple[str, dict[str, Any]]] = []
    expired_skus: set[str] = set()
    unknown_expired = 0
    for key, row in rows_by_id.items():
        if is_expired(row):
            if old := known_by_listing.get(key):
                expired_skus.add(old["sku"])
            else:
                unknown_expired += 1
            continue
        product_id = str(row.get("productId") or row.get("sku") or "")
        returned_ids.add(product_id)
        old = known_by_id.get(product_id) or known_by_listing.get(key)
        if not old:
            deferred.append((product_id, row))
            continue
        parsed = parse_item(row, old)
        if parsed:
            products.setdefault(parsed["sku"], parsed)

    # Trust the Actor's own baseline log message, not row counts or change types.
    # Only a complete set of first baselines is a full snapshot. Mixed new/existing
    # batch states conservatively carry missing known products to avoid false delists.
    # Explicit legacy resume runs remain non-incremental full snapshots.
    baseline = not incremental or (bool(batch_baselines) and all(batch_baselines))

    # Numeric IDs preserve old identities first. For the rare storefront ID change,
    # an unambiguous exact normalized title can preserve the old SKU too. Genuinely
    # new direct-Carrefour products receive their stable source ID with an empty
    # barcode suffix; no barcode is invented from the numeric product ID.
    title_matched = 0
    new_identities = 0
    for product_id, row in deferred:
        candidates = known_by_title.get(title_key(row.get("title") or row.get("name")), [])
        old = candidates[0] if len(candidates) == 1 and candidates[0]["sku"] not in products else None
        # A delta doesn't mention unchanged products, so there a namesake that hasn't expired is
        # still on sale: this is a second product, not the same one under a new ID.
        if old and not baseline and not old.get("delisted_at") and old["sku"] not in expired_skus:
            old = None
        if old:
            title_matched += 1
        else:
            new_identities += 1
            old = {
                "sku": f"{product_id}_", "barcode": None, "title": "", "brand": None,
                "category": "", "subcategory": "", "url": "", "image_url": None, "in_stock": True,
            }
        parsed = parse_item(row, old)
        if parsed:
            products.setdefault(parsed["sku"], parsed)

    carried = 0
    if incremental and not baseline:
        for product_id, old in known_by_id.items():
            if (product_id in returned_ids or old["sku"] in products or old["sku"] in expired_skus
                    or old.get("delisted_at")):
                continue
            products[old["sku"]] = {
                key: old.get(key) for key in (
                    "sku", "barcode", "title", "brand", "category", "subcategory", "url",
                    "image_url", "price", "original_price", "in_stock",
                )
            }
            carried += 1
    if not products:
        detail = run.get("statusMessage") or "no known Carrefour products matched"
        raise RuntimeError(f"Apify MAF returned no usable Carrefour products: {detail}")
    with_barcode = sum(1 for product in products.values() if product["barcode"])
    log.info(
        "[CARREFOUR] Apify MAF refreshed %d products (%d with barcodes) from %d rows; "
        "%d carried, %d expired (%d unknown), %d title-matched, %d new identities; baseline=%s",
        len(products), with_barcode, len(rows), carried, len(expired_skus) + unknown_expired, unknown_expired, title_matched, new_identities, baseline,
    )
    return list(products.values())
