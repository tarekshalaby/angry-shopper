"""Carrefour Egypt through two Apify Actors that bill per returned product.

changes    memo23/carrefour-uae-scraper reads every category and returns (and bills) only products
           that are new, repriced, or in/out of stock since its previous run. It remembers the
           last reading itself, under WATCHLIST, in our own Apify storage: price, stock and when
           it last saw each product, unchanged ones included. That tells us, for free, which
           products have gone (it never reports those).
full read  boring_internet_explorer/carrefour-scraper returns everything at a third of the price
           per row. By hand only, as an independent check.

Rows we paid for must reach the database: the next changes run won't repeat them. So every run
first collects the rows of all runs since the last successful scrape, e.g. of one whose save failed.
"""

import asyncio
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from carrefour_apify import (
    API_BASE, CATEGORY_URL_BASE, ROOT_CATEGORY_IDS, current_product_id, parse_item, title_key, wait_for_run,
)

log = logging.getLogger("carrefour.memo23")

CHANGES_ACTOR = "memo23~carrefour-uae-scraper"
FULL_ACTOR = "boring_internet_explorer~carrefour-scraper"
WATCHLIST = "angryshopper-carrefour"
MEMORY = f"carrefour-price-watch-{WATCHLIST}"   # the key-value store the Actor keeps it in
GONE_AFTER = 2   # a product missing from this many complete readings in a row has gone (one can miss ~20 by accident)
CHANGES_MAX_COST = 4.0   # the busiest run seen (23 Dec 2026, ~1,900 changes) would cost $2.70
FULL_MAX_COST = 10.0
MAX_ITEMS = 50_000
RETRY_WAITS = (5, 15, 30, 60, 120)
FIELDS = "productId,name,brand,price,originalPrice,inStock,productUrl,imageUrl"


class RetryReads(httpx.AsyncBaseTransport):
    """Repeat GETs after a brief Apify hiccup: a 502 while waiting must not lose a paid run.

    POSTs are never repeated: each one may start (and bill) another run.
    """

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        for wait in (*RETRY_WAITS, None):
            try:
                response = await self.inner.handle_async_request(request)
                if request.method != "GET" or wait is None or response.status_code not in {429, 500, 502, 503, 504}:
                    return response
                await response.aclose()
                problem = f"HTTP {response.status_code}"
            except httpx.TransportError as exc:
                if request.method != "GET" or wait is None:
                    raise
                problem = type(exc).__name__
            log.warning("[CARREFOUR] Apify: %s, trying again in %d s", problem, wait)
            await asyncio.sleep(wait)
        raise AssertionError("unreachable")

    async def aclose(self) -> None:
        await self.inner.aclose()


def category_urls() -> list[dict[str, str]]:
    return [{"url": CATEGORY_URL_BASE + category_id} for category_id in ROOT_CATEGORY_IDS]


def changes_input(max_products: int | None = None) -> dict[str, Any]:
    return {
        "startUrls": category_urls(), "language": "en", "maxItems": max_products or MAX_ITEMS,
        "trackPrices": True, "changesOnly": True, "watchlistName": WATCHLIST,
    }


def full_input() -> dict[str, Any]:
    return {"startUrls": category_urls(), "maxItems": 5_000, "proxyConfiguration": {"useApifyProxy": True}}


def from_changes(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "productId": str(row.get("productId") or ""), "name": row.get("name"), "brand": row.get("brand"),
        "price": row.get("price"), "regularPrice": row.get("originalPrice"), "available": row.get("inStock"),
        "url": row.get("productUrl"), "imageUrl": row.get("imageUrl"),
    }


def from_full(row: dict[str, Any]) -> dict[str, Any]:
    # This Actor calls "low stock" (a few left, still sold) out of stock, and lowercases brands.
    low = row.get("stockLevel") == "lowStock" and (row.get("stockQty") or 0) > 0
    return {
        "productId": str(row.get("id") or ""), "name": row.get("name"), "brand": None,
        "price": row.get("price"), "regularPrice": row.get("originalPrice"),
        "available": bool(row.get("inStock")) or low,
        "url": str(row.get("url") or "").split("?")[0], "imageUrl": str(row.get("image") or "").split("?")[0],
    }


def memory_size(log_text: str) -> tuple[int | None, int | None]:
    """How many products a changes run remembered at its start, and held at its end."""
    before = re.search(r"\[WATCH\] (\d+) EG products remembered", log_text)
    after = re.search(r"\[WATCH\] EG memory now holds (\d+) products", log_text)
    return (int(before.group(1)) if before else None, int(after.group(1)) if after else None)


def month_ago() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")


async def get_json(client: httpx.AsyncClient, path: str, **params: Any) -> Any:
    response = await client.get(path, params=params)
    response.raise_for_status()
    return response.json()


async def start(client: httpx.AsyncClient, actor: str, body: dict[str, Any], max_cost: float) -> dict[str, Any]:
    response = await client.post(f"/acts/{actor}/runs", params={"maxTotalChargeUsd": max_cost}, json=body)
    response.raise_for_status()
    run = response.json()["data"]
    log.info("[CARREFOUR] %s run %s started (cost cap $%.2f)", actor.split("~")[0], run["id"], max_cost)
    run = await wait_for_run(client, run)
    log.info("[CARREFOUR] run %s cost $%.4f", run["id"], float(run.get("usageTotalUsd") or 0))
    return run


async def run_log(client: httpx.AsyncClient, run: dict[str, Any]) -> str:
    response = await client.get(f"/actor-runs/{run['id']}/log")
    response.raise_for_status()
    return response.text


async def check_memory(client: httpx.AsyncClient, runs: list[dict[str, Any]]) -> None:
    """Refuse to pay again if the last run had forgotten what the one before it stored."""
    ours = []
    for run in runs:   # newest first
        text = await run_log(client, run)
        if f"({MEMORY})" in text:
            ours.append(memory_size(text))
        if len(ours) == 2:
            break
    if len(ours) == 2 and ours[1][1] and (ours[0][0] or 0) < 0.5 * ours[1][1]:
        raise RuntimeError(
            f"memo23 forgot its watchlist (held {ours[1][1]} products, then remembered {ours[0][0]}), so another run "
            "would bill the whole catalogue again. Check it, then run once with an explicit --max-cost"
        )


def is_complete(summary: dict[str, Any], held: int) -> bool:
    """Did a changes run read every category? Only then does a product's absence mean something."""
    lookups = summary.get("lookups") or []
    offered = sum(x.get("available") or 0 for x in lookups)   # products on two shelves count twice
    return (
        summary.get("watchlist") == MEMORY and len(lookups) == len(ROOT_CATEGORY_IDS) and offered >= 0.8 * held
        and not summary.get("failed") and not summary.get("stoppedAtLimit") and len(summary.get("notFound") or []) <= 4
    )


async def still_listed(client: httpx.AsyncClient, runs: list[dict[str, Any]]) -> dict[str, dict[str, Any]] | None:
    """The products Carrefour still lists, by ID, from the Actor's memory: `p` price, `s` in stock, `t` last seen.

    That memory isn't documented, so if it doesn't look as expected this returns None: then nothing is judged gone.
    """
    try:
        stores = (await get_json(client, "/key-value-stores", desc=1, limit=1000))["data"]["items"]
        # "-own" is the Actor's fallback when it may not open the first store.
        store = max((s for s in stores if s.get("name") in (MEMORY, f"{MEMORY}-own")), key=lambda s: s["modifiedAt"])
        memory = await get_json(client, f"/key-value-stores/{store['id']}/records/prices-EG")
        readings: list[str] = []
        for run in runs:   # newest first
            if run["status"] != "SUCCEEDED":
                continue
            response = await client.get(f"/key-value-stores/{run['defaultKeyValueStoreId']}/records/SUMMARY")
            if response.status_code == 200 and is_complete(response.json(), len(memory)):
                readings.append(run["startedAt"])
            if len(readings) == GONE_AFTER:
                listed = {product_id: x for product_id, x in memory.items() if x["t"] >= readings[-1] and x["p"] > 0}
                log.info("[CARREFOUR] memory: %d of %d products seen since %s",
                         len(listed), len(memory), readings[-1][:16])
                return listed
        log.warning("[CARREFOUR] only %d complete readings so far; not judging which products have gone", len(readings))
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError) as exc:
        log.error("[CARREFOUR] can't use memo23's memory (%s: %s); not judging which products have gone",
                  type(exc).__name__, str(exc)[:200])
    return None


async def fetch_all(
    known_products: list[dict[str, Any]],
    *,
    last_success: datetime | None,
    full: bool = False,
    paid_only: bool = False,
    max_products: int | None = None,
    max_cost: float | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Everything Carrefour lists now: fresh rows plus, after a changes run, the known products it still lists.

    `paid_only` starts nothing and costs nothing: it uses the rows of earlier runs that were never saved, and
    the Actor's memory.
    """
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        raise RuntimeError("APIFY_TOKEN is required to read Carrefour")
    headers = {
        "Authorization": f"Bearer {token}", "Accept": "application/json",
        "User-Agent": "AngryShopper/1.0 (+https://theangryshopper.com)",
    }
    rows: dict[str, dict[str, Any]] = {}
    listed: dict[str, dict[str, Any]] | None = None
    async with httpx.AsyncClient(
        base_url=API_BASE, headers=headers, timeout=httpx.Timeout(120, connect=30),
        transport=RetryReads(transport or httpx.AsyncHTTPTransport()),
    ) as client:
        async def collect(run: dict[str, Any]) -> int:
            items = await get_json(client, f"/datasets/{run['defaultDatasetId']}/items",
                                   format="json", clean="true", fields=FIELDS)
            rows.update((row["productId"], row) for row in map(from_changes, items) if row["productId"])
            return len(items)

        recent = (await get_json(client, f"/acts/{CHANGES_ACTOR}/runs", desc=1, limit=100))["data"]["items"]
        for run in reversed(recent):
            if last_success and datetime.fromisoformat(run["startedAt"].replace("Z", "+00:00")) <= last_success:
                continue
            while run["status"] in {"READY", "RUNNING"}:   # left behind by a scrape that was cut off
                await asyncio.sleep(15)
                run = (await get_json(client, f"/actor-runs/{run['id']}"))["data"]
            log.info("[CARREFOUR] %d rows from run %s (%s, $%.2f), not saved yet", await collect(run), run["id"],
                     run["status"], float(run.get("usageTotalUsd") or 0))

        if full:
            run = await start(client, FULL_ACTOR, full_input(), max_cost or FULL_MAX_COST)
            failed = re.findall(r'"requestsFailed":(\d+)', await run_log(client, run))
            if not failed or int(failed[-1]):
                raise RuntimeError(f"the full read missed pages ({failed[-1] if failed else 'no summary'}); not using it")
            items = await get_json(client, f"/datasets/{run['defaultDatasetId']}/items", format="json", clean="true")
            rows = {row["productId"]: row for row in map(from_full, items) if row["productId"]}
            log.info("[CARREFOUR] full read: %d products in %d of %d categories", len(rows),
                     len({item.get("categoryId") for item in items}), len(ROOT_CATEGORY_IDS))
        else:
            if paid_only:
                if not recent:
                    raise RuntimeError("there is no earlier run to use")
                run = recent[0]
            else:
                if max_cost is None:
                    await check_memory(client, recent)
                run = await start(client, CHANGES_ACTOR, changes_input(max_products), max_cost or CHANGES_MAX_COST)
            changed = 0 if paid_only else await collect(run)   # with paid_only, already collected if not saved yet
            summary = await get_json(client, f"/key-value-stores/{run['defaultKeyValueStoreId']}/records/SUMMARY")
            remembered, held = memory_size(await run_log(client, run))
            lookups = summary.get("lookups") or []
            log.info("[CARREFOUR] %d changed rows; %d products on offer in %d categories; memory %s -> %s",
                     changed, sum(x.get("available") or 0 for x in lookups), len(lookups), remembered, held)
            missed = [str(x) for x in summary.get("failed") or []] + [str(x) for x in summary.get("notFound") or []]
            stopped = bool(summary.get("stoppedAtLimit"))
            if missed:
                log.warning("[CARREFOUR] categories not read, keeping their last known prices: %s", ", ".join(missed)[:500])
            if stopped and max_products is None:
                log.error("[CARREFOUR] stopped at the cost cap; the rest follows in the next run")
            if len(missed) > len(ROOT_CATEGORY_IDS) // 4:
                raise RuntimeError(f"{len(missed)} of {len(ROOT_CATEGORY_IDS)} Carrefour categories could not be read")
            month = [float(r.get("usageTotalUsd") or 0) for r in [run, *recent] if r["startedAt"] >= month_ago()]
            log.info("[CARREFOUR] memo23 over the last 30 days: %d runs, $%.2f", len(month), sum(month))
            listed = await still_listed(client, list({r["id"]: r for r in [run, *recent]}.values()))
            if paid_only and not rows and listed is None:
                raise RuntimeError("no unsaved rows, and the memory can't be used")

    products = assemble(known_products, rows, listed, whole=full)
    compare(known_products, products)
    return products


def compare(known_products: list[dict[str, Any]], products: list[dict[str, Any]]) -> None:
    """Log what saving these products would change."""
    listed = {old["sku"]: old for old in known_products if not old.get("delisted_at")}
    pairs = [(listed[p["sku"]], p) for p in products if p["sku"] in listed]
    ratios = sorted(((float(p["price"]) / float(old["price"]), old, p) for old, p in pairs
                     if old.get("price") and abs(float(p["price"]) - float(old["price"])) >= 0.01), key=lambda x: x[0])
    log.info("[CARREFOUR] of %d listed products: %d still listed, %d gone; %d prices changed (%d by more than half); "
             "stock: %d back, %d out", len(listed), len(pairs), len(listed) - len(pairs), len(ratios),
             sum(not 0.5 <= ratio <= 1.5 for ratio, _, _ in ratios),
             sum(bool(p["in_stock"]) and not old["in_stock"] for old, p in pairs),
             sum(bool(old["in_stock"]) and not p["in_stock"] for old, p in pairs))
    for _, old, p in ratios[:5] + ratios[5:][-5:]:
        log.info("[CARREFOUR]   %s: %s -> %s", p["title"][:60], old["price"], p["price"])


def assemble(
    known_products: list[dict[str, Any]],
    rows: dict[str, dict[str, Any]],
    listed: dict[str, dict[str, Any]] | None,
    *,
    whole: bool = False,
) -> list[dict[str, Any]]:
    """Fresh rows plus the known products that are still `listed` (all of them if that's unknown).

    `whole`: the rows are the entire catalogue, so nothing is added to them.
    """
    by_id: dict[str, dict[str, Any]] = {}
    by_title: dict[str, list[dict[str, Any]]] = {}
    for old in known_products:
        # A listed product wins over a delisted one with the same ID.
        for product_id in {old["sku"].split("_", 1)[0], current_product_id(old)}:
            if product_id.isdigit() and (product_id not in by_id or by_id[product_id].get("delisted_at")):
                by_id[product_id] = old
        if key := title_key(old.get("title")):
            by_title.setdefault(key, []).append(old)

    seen = {by_id[product_id]["sku"]: reading for product_id, reading in (listed or {}).items() if product_id in by_id}
    taken = {by_id[product_id]["sku"] for product_id in rows if product_id in by_id}

    def has_gone(old: dict[str, Any]) -> bool:
        return whole or (bool(old.get("delisted_at")) if listed is None else old["sku"] not in seen)

    products: dict[str, dict[str, Any]] = {}
    new = renamed = 0
    for product_id, row in rows.items():
        old = by_id.get(product_id)
        if not old:
            # Carrefour sometimes gives a product a new ID: keep ours if its namesake has gone.
            same = [p for p in by_title.get(title_key(row["name"]), []) if p["sku"] not in taken]
            if len(same) == 1 and has_gone(same[0]):
                old = same[0]
                taken.add(old["sku"])
                renamed += 1
            else:
                new += 1
                old = {"sku": f"{product_id}_"}
        parsed = parse_item(row, old)
        if parsed:
            if str(old.get("image_url") or "").split("?")[0] == parsed["image_url"]:
                parsed["image_url"] = old["image_url"]   # the same photo, stored with a resize parameter
            products.setdefault(parsed["sku"], parsed)

    read, back, corrected = len(products), 0, 0
    if not whole:
        for old in known_products:
            if old["sku"] in products or has_gone(old):
                continue
            product = {key: old.get(key) for key in (
                "sku", "barcode", "title", "brand", "category", "subcategory", "url", "image_url",
                "price", "original_price", "in_stock")}
            if reading := seen.get(old["sku"]):
                price = round(float(reading["p"]), 2)
                if old.get("price") is None or abs(price - float(old["price"])) >= 0.01:
                    on_promotion = float(old.get("original_price") or 0) > float(old.get("price") or 0)
                    product["price"] = price
                    product["original_price"] = max(price, float(old["original_price"])) if on_promotion else price
                    corrected += 1
                product["in_stock"] = bool(reading["s"])
                back += bool(old.get("delisted_at"))
            products[old["sku"]] = product
    nameless = sum(product_id not in by_id and product_id not in rows for product_id in listed or {})
    log.info("[CARREFOUR] %d products: %d read, %d unchanged, %d new, %d with a new ID, %d back at their old price",
             len(products), read, len(products) - read, new, renamed, back)
    if corrected or nameless:
        log.warning("[CARREFOUR] memory check: %d prices corrected; %d listed products we have no details for",
                    corrected, nameless)
    return list(products.values())
