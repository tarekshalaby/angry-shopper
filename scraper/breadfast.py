"""
Breadfast scraper — one dark store's supermarket catalogue from the JSON API the app uses.

Breadfast is app-only, but its app reads plain JSON that needs no login:

    /warehouses-service/warehouses/subcategories?screen=Supermarket&serve=now&warehouseId=…
        → category tree (≈23 categories, ≈220 shelves)
    /warehouses-service/warehouses/subcategories/{shelf id}?serve=now&warehouseId=…
        → every product on that shelf, in one response

Prices and stock are per warehouse (dark store); we track the one that serves Dokki.
Breadfast has no barcodes and no product web pages, so products are matched to other
stores by name and size, and offers link nowhere. Requests identify themselves honestly.

Usage:
    python scraper/breadfast.py [--dry-run] [--max-shelves N]
"""

import argparse
import asyncio
import logging
import os
import sys
from typing import Any

import httpx
from dotenv import load_dotenv
from supabase import create_client

import robots
from bot import USER_AGENT
from gaps import Gaps
from store_db import finish_run, save_products, start_run

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("breadfast")
logging.getLogger("httpx").setLevel(logging.WARNING)

WAREHOUSE_ID = "69de2061d0d4df1b5bd3f5e5"     # the dark store serving Dokki
BASE = "https://www.breadfast.com/warehouses-service/warehouses"
REQUEST_DELAY = 1.5
MAX_RETRIES = 3
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
    "Accept-Language": "en",
}


class Refused(RuntimeError):
    """Breadfast doesn't let this machine in, so there's no point in asking for the other shelves."""


def parse_item(item: dict[str, Any], category: str, subcategory: str) -> dict[str, Any] | None:
    try:
        price = float(item["price"])
        sale = float(item.get("salePrice") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    name = ((item.get("name") or {}).get("en") or "").strip()
    if price <= 0 or not item.get("id") or not name or item.get("productType") not in (None, "single"):
        return None
    current = sale if 0 < sale < price else price
    return {
        "sku": str(item["id"]),
        "barcode": None,
        "title": name,
        "brand": ((item.get("brand") or {}).get("en") or None),
        "category": category,
        "subcategory": subcategory,
        "url": None,
        "image_url": item.get("image") or None,
        "price": round(current, 2),
        "original_price": round(price, 2),
        "in_stock": (item.get("stock") or 0) > 0,
    }


async def get_json(client: httpx.AsyncClient, url: str, params: dict[str, Any]) -> Any:
    for attempt in range(1, MAX_RETRIES + 1):
        await asyncio.sleep(REQUEST_DELAY)
        try:
            r = await client.get(url, params=params)
            r.raise_for_status()
            if "json" not in r.headers.get("content-type", ""):
                raise RuntimeError(f"not JSON ({r.headers.get('content-type')})")
            return r.json()
        except (httpx.HTTPError, ValueError, RuntimeError) as e:
            if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (401, 403):
                why = "asked for a browser check" if e.response.headers.get("cf-mitigated") else "refused the request"
                raise Refused(f"breadfast.com {why} ({e.response.status_code})") from e
            if attempt == MAX_RETRIES:
                raise
            log.warning("[BREADFAST] %s failed (%s), retry %d", url, e, attempt)
            await asyncio.sleep(5 * attempt)
    raise AssertionError("unreachable")


async def fetch_all(max_shelves: int | None = None) -> tuple[list[dict[str, Any]], Gaps]:
    products: dict[str, dict[str, Any]] = {}
    gaps = Gaps()
    base = {"serve": "now", "warehouseId": WAREHOUSE_ID}
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=False) as client:
        await robots.check(client, f"{BASE}/subcategories?serve=now", f"{BASE}/subcategories/1?serve=now", pace=REQUEST_DELAY)
        tree = (await get_json(client, f"{BASE}/subcategories", {**base, "screen": "Supermarket"}))["data"]
        shelves = [(c, s) for c in tree.get("categories") or [] for s in c.get("subcategories") or []]
        log.info("[BREADFAST] %d categories, %d shelves", len(tree.get("categories") or []), len(shelves))
        if max_shelves:
            shelves = shelves[:max_shelves]

        for i, (cat, sub) in enumerate(shelves, 1):
            label = f"{cat['name']} → {sub['name']}"
            try:
                items = await get_json(client, f"{BASE}/subcategories/{sub['id']}", base)
            except Refused:
                raise
            except Exception as e:
                gaps.missed(f"BREADFAST → {label}", e)
                continue
            gaps.read()
            for item in items if isinstance(items, list) else []:
                parsed = parse_item(item, cat["name"], sub["name"])
                if parsed:
                    products.setdefault(parsed["sku"], parsed)
            log.info("[BREADFAST → %s] shelf %d/%d — %d items", label, i, len(shelves),
                     len(items) if isinstance(items, list) else 0)

    log.info("[BREADFAST] fetched %d products", len(products))
    return list(products.values()), gaps


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-shelves", type=int, help="only fetch the first N shelves (testing)")
    args = parser.parse_args()

    if args.dry_run:
        items, _ = asyncio.run(fetch_all(args.max_shelves))
        for p in items[:5]:
            log.info("  %s", p)
        return 0 if items else 1

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    vendor_id = db.table("vendors").select("id").eq("slug", "breadfast").single().execute().data["id"]
    run_id = start_run(db, vendor_id)
    try:
        items, gaps = asyncio.run(fetch_all())
        if not items:
            raise RuntimeError("no products fetched")
        changes = save_products(db, "BREADFAST", vendor_id, items, gaps)
        finish_run(db, run_id, products_seen=len(items), price_changes=changes)
        return 0
    except Exception as e:
        log.exception("[BREADFAST] run failed")
        finish_run(db, run_id, error=str(e) or repr(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
