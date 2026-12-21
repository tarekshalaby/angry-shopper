"""
Talabat grocery scraper — one storefront's catalogue from talabat.com's grocery JSON.

Used for two stores (--store):
  talabat    Talabat Mart, Dokki El Galaa Square branch (dark store)
  carrefour  Carrefour Obour Hypermarket, as listed on Talabat (the largest Carrefour range
             there: ~9k products vs 4.7–8.8k at other Cairo branches). carrefouregypt.com itself
             refuses automated requests (Akamai), so Talabat's listing is our source;
             prices there may differ from Carrefour's own app.

Prices and stock are per branch. Each shelf (sub-category) is one JSON listing of 20 items
per page:

    /_next/data/manifests/grocery-items.json?aid=…&branchId=…&categorySlug=…&subCategorySlug=…

The first response also carries the full category tree, which drives the rest of the run.
Requests identify themselves honestly: our own User-Agent, plus the X-AngryShopper-Key header
when TALABAT_ACCESS_KEY is set, so Talabat can recognise us and let us through with one
Cloudflare exception. Without that exception talabat.com blocks local runs, and since 15 Dec
2026 its grocery pages answer GitHub Actions with a browser check (403). This scraper then
stops after one request and the other stores carry on.

Usage:
    python scraper/talabat.py [--store talabat|carrefour] [--dry-run] [--max-shelves N]
"""

import argparse
import asyncio
import logging
import math
import os
import re
import sys
from typing import Any

import httpx
from dotenv import load_dotenv
from supabase import create_client

from store_db import finish_run, save_products, start_run

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("talabat")

# vendor slug → Talabat branch. seed: any shelf of that branch; its response carries the tree.
STOREFRONTS: dict[str, dict[str, Any]] = {
    "talabat": {"label": "TALABAT", "id": 613174, "slug": "dokki-el-galaa-square", "area_id": 8208,
                "seed": ("bakery", "fresh-bakes-pastries")},
    "carrefour": {"label": "CARREFOUR", "id": 743106, "slug": "carrefour-obour-hyper-market",
                  "area_id": 8035, "seed": ("electronics", "kitchen-appliances")},
}
logging.getLogger("httpx").setLevel(logging.WARNING)

BRANCH: dict[str, Any] = STOREFRONTS["talabat"]
FEED_URL = "https://www.talabat.com/_next/data/manifests/grocery-items.json"
SHELF_URL = "https://www.talabat.com/egypt/grocery/{branch}/{slug}/{cat}/{sub}?aid={aid}"
PAGE_SIZE = 20
REQUEST_DELAY = 1.5
MAX_RETRIES = 3
HEADERS = {
    "User-Agent": "AngryShopper/1.0 (+https://theangryshopper.com)",
    "Accept": "application/json",
    "Accept-Language": "en",
}
if ACCESS_KEY := os.environ.get("TALABAT_ACCESS_KEY", "").strip():
    HEADERS["X-AngryShopper-Key"] = ACCESS_KEY

GTIN_RE = re.compile(r"0?(\d{12,13})")


def gtin(attributes: list[dict[str, Any]]) -> str | None:
    """Talabat lists the GTIN-14 among unnamed attributes; return it as EAN-13 (or UPC as 13)."""
    for a in attributes or []:
        m = GTIN_RE.fullmatch(str(a.get("value") or ""))
        if m:
            code = m.group(1).zfill(13)
            if not code.startswith("2"):        # in-store codes (weighed items)
                return code
    return None


def parse_item(item: dict[str, Any], category: str, subcategory: str, shelf_url: str) -> dict[str, Any] | None:
    try:
        price = float(item["price"])
        original = float(item.get("originalPrice") or price)
    except (KeyError, TypeError, ValueError):
        return None
    if price <= 0 or not item.get("sku"):
        return None
    image = item.get("image") or ((item.get("images") or [None])[0])
    return {
        "sku": str(item["sku"]),
        "barcode": gtin(item.get("attributes") or []),
        "title": (item.get("title") or "").strip(),
        "brand": None,
        "category": category,
        "subcategory": subcategory,
        "url": shelf_url,
        "image_url": image,
        "price": round(price, 2),
        "original_price": round(max(original, price), 2),
        "in_stock": bool(item.get("inStock")),
    }


async def fetch_page(client: httpx.AsyncClient, cat: str, sub: str, page: int) -> dict[str, Any]:
    params = {
        "aid": BRANCH["area_id"], "countrySlug": "egypt", "vertical": "grocery",
        "branchId": BRANCH["id"], "branchSlug": BRANCH["slug"],
        "categorySlug": cat, "subCategorySlug": sub,
    }
    if page > 1:
        params["page"] = page
    for attempt in range(1, MAX_RETRIES + 1):
        await asyncio.sleep(REQUEST_DELAY)
        try:
            r = await client.get(FEED_URL, params=params)
            r.raise_for_status()
            if "json" not in r.headers.get("content-type", ""):
                raise RuntimeError(f"not JSON ({r.headers.get('content-type')})")
            return r.json()["pageProps"]["initialState"]
        except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as e:
            if isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 403:
                why = "asked for a browser check" if e.response.headers.get("cf-mitigated") else "refused the request"
                raise RuntimeError(f"talabat.com {why} (403)") from e
            if attempt == MAX_RETRIES:
                raise
            log.warning("[%s → %s/%s] page %d failed (%s), retry %d", BRANCH["label"], cat, sub, page, e, attempt)
            await asyncio.sleep(5 * attempt)
    raise AssertionError("unreachable")


async def fetch_all(max_shelves: int | None = None) -> list[dict[str, Any]]:
    products: dict[str, dict[str, Any]] = {}
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=False) as client:
        seed = await fetch_page(client, *BRANCH["seed"], 1)
        tree = seed.get("categories") or []
        shelves = [(c, s) for c in tree for s in (c.get("subCategories") or []) if s.get("count")]
        log.info("[%s] %d categories, %d shelves, %d products listed", BRANCH["label"],
                 len(tree), len(shelves), sum(s.get("count") or 0 for _, s in shelves))
        if max_shelves:
            shelves = shelves[:max_shelves]

        for cat, sub in shelves:
            label = f"{cat['name']} → {sub['name']}"
            url = SHELF_URL.format(branch=BRANCH["id"], slug=BRANCH["slug"], cat=cat["slug"],
                                   sub=sub["slug"], aid=BRANCH["area_id"])
            pages = max(1, math.ceil((sub.get("count") or 0) / PAGE_SIZE))
            seen_first: set[str] = set()
            page = 1
            while page <= pages:
                try:
                    state = await fetch_page(client, cat["slug"], sub["slug"], page)
                except RuntimeError as e:
                    if "403" in str(e):
                        raise
                    log.error("[%s → %s] page %d failed: %s", BRANCH["label"], label, page, e)
                    break
                except Exception as e:
                    log.error("[%s → %s] page %d failed: %s", BRANCH["label"], label, page, e)
                    break
                data = state.get("itemsData") or {}
                items = data.get("items") or []
                pages = data.get("pageCount") or pages
                ids = {i.get("id") for i in items}
                if page == 1:
                    seen_first = ids
                elif ids and ids == seen_first:
                    log.warning("[%s → %s] page %d repeats page 1; paging not supported?", BRANCH["label"], label, page)
                    break
                for item in items:
                    parsed = parse_item(item, cat["name"], sub["name"], url)
                    if parsed:
                        products.setdefault(parsed["sku"], parsed)
                log.info("[%s → %s] page %d/%d — %d items", BRANCH["label"], label, page, pages, len(items))
                if not items:
                    break
                page += 1

    with_barcode = sum(1 for p in products.values() if p["barcode"])
    log.info("[%s] fetched %d products (%d with barcodes)", BRANCH["label"], len(products), with_barcode)
    return list(products.values())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--store", choices=sorted(STOREFRONTS), default="talabat")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-shelves", type=int, help="only fetch the first N shelves (testing)")
    args = parser.parse_args()
    global BRANCH
    BRANCH = STOREFRONTS[args.store]

    if args.dry_run:
        items = asyncio.run(fetch_all(args.max_shelves))
        for p in items[:5]:
            log.info("  %s", p)
        return 0 if items else 1

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    vendor_id = db.table("vendors").select("id").eq("slug", args.store).single().execute().data["id"]
    run_id = start_run(db, vendor_id)
    try:
        items = asyncio.run(fetch_all())
        if not items:
            raise RuntimeError("no products fetched")
        changes = save_products(db, BRANCH["label"], vendor_id, items)
        finish_run(db, run_id, products_seen=len(items), price_changes=changes)
        return 0
    except Exception as e:
        log.exception("[%s] run failed", BRANCH["label"])
        finish_run(db, run_id, error=str(e) or repr(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
