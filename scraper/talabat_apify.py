"""Optional Apify transport for Talabat grocery catalogues.

Uses the maintained scrapesage/talabat-scraper Actor, whose product rows include the
same SKU and GTIN values as Talabat's web JSON. This module only talks to Apify; it
never sends requests to Talabat or changes persistence. Enable it explicitly with
``talabat.py --source apify`` after a small live validation run.
"""

import asyncio
import logging
import os
import re
from typing import Any

import httpx

log = logging.getLogger("talabat.apify")

API_BASE = "https://api.apify.com/v2"
ACTOR_ID = "scrapesage~talabat-scraper"
POLL_INTERVAL = 15
RUN_TIMEOUT = 60 * 60
FULL_CATALOGUE = 100_000
GTIN_RE = re.compile(r"0?(\d{12,13})")


def actor_input(branch: dict[str, Any], max_products: int | None) -> dict[str, Any]:
    """Target exactly one known Egyptian shop; disable every paid add-on we do not use."""
    payload: dict[str, Any] = {
        "country": "egypt",
        "branchIds": [str(branch["id"])],
        "vendorType": "grocery",
        "maxRestaurants": 1,
        "includeMenu": False,
        "includeItemDetails": True,
        "includeArabicNames": False,
        "includeReviews": False,
        "includeMerchantLeads": False,
        "includeGroceryProducts": True,
        "maxProductsPerStore": max_products or FULL_CATALOGUE,
        "language": "en",
        "monitorMode": False,
        "proxy": {"useApifyProxy": True},
    }
    if country := os.environ.get("APIFY_PROXY_COUNTRY", "").strip().upper():
        payload["proxy"] = {
            "useApifyProxy": True,
            "apifyProxyGroups": ["RESIDENTIAL"],
            "apifyProxyCountry": country,
        }
    return payload


def barcode(value: Any) -> str | None:
    match = GTIN_RE.fullmatch(str(value or ""))
    if not match:
        return None
    code = match.group(1).zfill(13)
    return None if code.startswith("2") else code


def in_stock(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "in stock", "instock"}
    return bool(value)


def parse_item(item: dict[str, Any]) -> dict[str, Any] | None:
    try:
        price = float(item["price"])
        original = float(item.get("originalPrice") or price)
        sku = str(item["sku"]).strip()
    except (KeyError, TypeError, ValueError):
        return None
    title = str(item.get("name") or item.get("title") or "").strip()
    if price <= 0 or not sku or not title:
        return None
    images = item.get("images") or []
    image = (
        item.get("image")
        or item.get("imageUrl")
        or item.get("imageURL")
        or (images[0] if images and isinstance(images[0], str) else None)
    )
    return {
        "sku": sku,
        "barcode": barcode(item.get("barcode")),
        "title": title,
        "brand": item.get("brand") or None,
        "category": item.get("category") or "",
        "subcategory": item.get("subCategory") or item.get("subcategory") or "",
        "url": item.get("productUrl") or item.get("url") or "",
        "image_url": image,
        "price": round(price, 2),
        "original_price": round(max(original, price), 2),
        "in_stock": in_stock(item.get("inStock")),
    }


async def fetch_all(
    branch: dict[str, Any],
    *,
    max_products: int | None = None,
    max_cost: float = 30,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Run one Actor job, wait for it, and return its complete product list.

    maxTotalChargeUsd is a hard spend ceiling for this one store run. The token is
    sent as a Bearer header so it cannot leak through logged query strings.
    """
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        raise RuntimeError("APIFY_TOKEN is required for --source apify")
    if max_cost <= 0:
        raise ValueError("max_cost must be positive")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "AngryShopper/1.0 (+https://theangryshopper.com)",
    }
    timeout = httpx.Timeout(120, connect=30)
    async with httpx.AsyncClient(
        base_url=API_BASE, headers=headers, timeout=timeout, transport=transport
    ) as client:
        response = await client.post(
            f"/acts/{ACTOR_ID}/runs",
            params={"maxTotalChargeUsd": max_cost},
            json=actor_input(branch, max_products),
        )
        response.raise_for_status()
        run = response.json()["data"]
        run_id = run["id"]
        dataset_id = run["defaultDatasetId"]
        log.info("[%s] Apify run %s started (cost cap $%.2f)", branch["label"], run_id, max_cost)

        waited = 0
        while run.get("status") not in {"SUCCEEDED", "FAILED", "ABORTING", "ABORTED", "TIMED-OUT"}:
            if waited >= RUN_TIMEOUT:
                raise RuntimeError(f"Apify run {run_id} did not finish within {RUN_TIMEOUT // 60} minutes")
            await asyncio.sleep(POLL_INTERVAL)
            waited += POLL_INTERVAL
            response = await client.get(f"/actor-runs/{run_id}")
            response.raise_for_status()
            run = response.json()["data"]
            log.info("[%s] Apify run is %s", branch["label"], run.get("status"))
        if run.get("status") != "SUCCEEDED":
            detail = run.get("statusMessage") or run.get("status")
            raise RuntimeError(f"Apify run {run_id} failed: {detail}")

        response = await client.get(
            f"/datasets/{dataset_id}/items",
            params={"format": "json", "clean": "true", "limit": FULL_CATALOGUE},
        )
        response.raise_for_status()
        rows = response.json()

    matching_stores = [
        row for row in rows
        if row.get("type") == "restaurant" and str(row.get("branchId")) == str(branch["id"])
    ]
    if not matching_stores:
        detail = run.get("statusMessage") or "no status details returned"
        raise RuntimeError(
            f"Apify returned no matching store row for branch {branch['id']}: {detail}"
        )

    products: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.get("type") != "product":
            continue
        parsed = parse_item(row)
        if parsed:
            products.setdefault(parsed["sku"], parsed)
    with_barcode = sum(1 for product in products.values() if product["barcode"])
    log.info(
        "[%s] Apify returned %d products (%d with barcodes) from %d rows",
        branch["label"], len(products), with_barcode, len(rows),
    )
    return list(products.values())
