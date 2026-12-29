"""
Talabat grocery scraper — one storefront's catalogue per run.

Used for two stores (--store):
  talabat    Talabat Mart, Dokki El Galaa Square branch (dark store)
  carrefour  Carrefour Obour Hypermarket, as listed on Talabat (the largest Carrefour range
             there: ~9k products vs 4.7–8.8k at other Cairo branches). carrefouregypt.com itself
             refuses automated requests (Akamai), so Talabat's listing is our source;
             prices there may differ from Carrefour's own app.

Sources (--source, or TALABAT_SOURCE / CARREFOUR_SOURCE):
  web (default)  talabat.com's grocery JSON, one request per shelf page. Its first response
                 carries the full category tree. Requests carry our name and, once Cloudflare
                 has approved our bot, a signature that proves it (bot.py). Cloudflare has blocked
                 this route since 15 Dec 2026.
  apify          Experimental scrapesage/talabat-scraper transport. Four live probes on
                 22 Dec 2026 returned no products because Talabat still blocked the Actor
                 (including its Egypt residential proxy), so this is not a working replacement.
                 Requires APIFY_TOKEN and a hard per-run cost cap; empty/wrong-store results fail.
  memo23         Carrefour only: carrefour_memo23.py. Pays only for changed products, so it runs
                 twice a day; what has gone comes from the Actor's memory, for free.
  apify-maf      Carrefour only, the previous source: blackfalcondata/carrefour-maf-scraper reads small Carrefour
                 Egypt category URLs directly. It refreshes existing products by their shared
                 numeric product ID and preserves SKUs, barcodes and missing stable fields.
                 Large roots are split because the provider truncates them; direct subcategory
                 URLs also avoid errors from its rayonIds route. Failed categories are retried
                 in batches of 20. Incremental runs use three independent 40/40/11-category
                 states, buy only changed/expired rows and carry unchanged products forward
                 from the database. APIFY_RUN_ID safely replays a dry run's full or delta
                 datasets for the production write (see CLAUDE.md).

Usage:
    python scraper/talabat.py [--store talabat|carrefour] [--source web|apify|apify-maf] [--dry-run]
    python scraper/talabat.py --source apify --dry-run --max-products 50 --max-cost 1
    python scraper/talabat.py --store carrefour --source apify-maf --dry-run --max-products 50 --max-cost 1
    python scraper/talabat.py [--max-shelves N]  # web-source testing only
"""

import argparse
import asyncio
import logging
import math
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any

import httpx
from dotenv import load_dotenv
from supabase import create_client

import robots
from bot import USER_AGENT, approved, signature
from gaps import Gaps
from store_db import fetch_all as fetch_product_rows
from store_db import finish_run, last_success, save_products, start_run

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
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
    "Accept-Language": "en",
}

GTIN_RE = re.compile(r"0?(\d{12,13})")
MIN_FULL_PRODUCTS = {"talabat": 6_000, "carrefour": 7_000}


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


async def fetch_page(client: httpx.AsyncClient, cat: str, sub: str, page: int, signed: bool) -> dict[str, Any]:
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
            proof = await signature(client, "www.talabat.com") if signed else None
            r = await client.get(FEED_URL, params=params, headers=proof)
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


async def fetch_all(max_shelves: int | None = None) -> tuple[list[dict[str, Any]], Gaps]:
    products: dict[str, dict[str, Any]] = {}
    gaps = Gaps()
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=False) as client:
        signed = await approved(client)
        log.info("[%s] %s", BRANCH["label"],
                 "signing requests" if signed else "not signing requests: Cloudflare hasn't approved our bot yet")
        await robots.check(client, f"{FEED_URL}?page=2", pace=REQUEST_DELAY,
                           proof=(lambda: signature(client, "www.talabat.com")) if signed else None)
        seed = await fetch_page(client, *BRANCH["seed"], 1, signed)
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
                    state = await fetch_page(client, cat["slug"], sub["slug"], page, signed)
                except RuntimeError as e:
                    if "403" in str(e):
                        raise
                    gaps.missed(f"{BRANCH['label']} → {label}, page {page}", e)
                    break
                except Exception as e:
                    gaps.missed(f"{BRANCH['label']} → {label}, page {page}", e)
                    break
                gaps.read()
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
    return list(products.values()), gaps


async def fetch_source(
    source: str,
    *,
    max_shelves: int | None = None,
    max_products: int | None = None,
    max_cost: float | None = None,
    known_products: list[dict[str, Any]] | None = None,
    last_good: datetime | None = None,
    full_read: bool = False,
    paid_only: bool = False,
) -> tuple[list[dict[str, Any]], Gaps]:
    """The products, and the pages that couldn't be read. The Apify sources judge for themselves what has gone."""
    if source == "memo23":
        from carrefour_memo23 import fetch_all as fetch_carrefour

        return await fetch_carrefour(
            known_products or [], last_success=last_good, full=full_read, paid_only=paid_only,
            max_products=max_products, max_cost=max_cost,
        ), Gaps()
    max_cost = 30 if max_cost is None else max_cost
    if source == "apify":
        from talabat_apify import fetch_all as fetch_apify

        return await fetch_apify(BRANCH, max_products=max_products, max_cost=max_cost), Gaps()
    if source == "apify-maf":
        from carrefour_apify import fetch_all as fetch_carrefour_apify

        return await fetch_carrefour_apify(
            known_products or [], max_products=max_products, max_cost=max_cost,
        ), Gaps()
    return await fetch_all(max_shelves)


def validate_items(store: str, source: str, items: list[dict[str, Any]], max_products: int | None) -> None:
    if not items:
        raise RuntimeError("no products fetched")
    minimum = MIN_FULL_PRODUCTS[store]
    if source in {"apify", "apify-maf", "memo23"} and max_products is None and len(items) < minimum:
        raise RuntimeError(
            f"incomplete {store} catalogue: {len(items)} products, expected at least {minimum}; "
            "not recording this run as successful"
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--store", choices=sorted(STOREFRONTS), default="talabat")
    parser.add_argument("--source", choices=("web", "apify", "apify-maf", "memo23"), default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-shelves", type=int, help="web: only fetch the first N shelves (testing)")
    parser.add_argument("--max-products", type=int, help="Apify: cap products for a small validation run")
    parser.add_argument("--max-cost", type=float,
                        help="Apify: hard USD spend cap per run (default 30; memo23: 4, or 10 for --full-read)")
    parser.add_argument("--paid-only", action="store_true",
                        help="memo23: start (and pay for) nothing; use earlier runs' unsaved rows and memo23's memory")
    parser.add_argument("--full-read", action="store_true",
                        help="memo23: read the whole catalogue instead of the changes, to find products that have gone")
    parser.add_argument("--min-hours", type=float, default=0,
                        help="skip (successfully) if the last good scrape finished less than this many hours ago")
    args = parser.parse_args()
    if args.max_products is not None and args.max_products <= 0:
        parser.error("--max-products must be positive")
    if args.source is None:
        specific = "CARREFOUR_SOURCE" if args.store == "carrefour" else "TALABAT_SOURCE"
        args.source = (
            os.environ.get(specific, "").strip()
            or os.environ.get("TALABAT_SOURCE", "").strip()
            or "web"
        )
    if args.source in {"apify-maf", "memo23"} and args.store != "carrefour":
        parser.error(f"--source {args.source} is only valid with --store carrefour")
    if (args.full_read or args.paid_only) and args.source != "memo23":
        parser.error("--full-read and --paid-only need --source memo23")
    global BRANCH
    BRANCH = STOREFRONTS[args.store]

    db = None
    vendor_id = None
    known_products = None
    last_good = None
    if args.source in {"apify-maf", "memo23"}:
        db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
        vendor_id = db.table("vendors").select("id").eq("slug", args.store).single().execute().data["id"]
        last_good = last_success(db, vendor_id)
        # Going by the last success (not the clock) means a failed morning crawl is retried in the evening.
        if args.min_hours > 0 and last_good and not args.dry_run:
            hours = (datetime.now(timezone.utc) - last_good).total_seconds() / 3600
            if hours < args.min_hours:
                log.info("[%s] last good scrape was %.1f h ago (under %g h): not paying for another",
                         BRANCH["label"], hours, args.min_hours)
                return 0
        known_products = fetch_product_rows(
            db, "products",
            "sku,barcode,title,brand,category,subcategory,url,image_url,price,original_price,in_stock,delisted_at",
            key="sku", vendor_id=("eq", vendor_id),
        )

    if args.dry_run:
        try:
            items, _ = asyncio.run(fetch_source(
                args.source, max_shelves=args.max_shelves,
                max_products=args.max_products, max_cost=args.max_cost,
                known_products=known_products, last_good=last_good, full_read=args.full_read, paid_only=args.paid_only,
            ))
            validate_items(args.store, args.source, items, args.max_products)
        except Exception as e:
            log.error("[%s] dry run failed: %s", BRANCH["label"], e)
            return 1
        for p in items[:5]:
            log.info("  %s", p)
        return 0

    if db is None:
        db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
        vendor_id = db.table("vendors").select("id").eq("slug", args.store).single().execute().data["id"]
    run_id = start_run(db, vendor_id)
    try:
        items, gaps = asyncio.run(fetch_source(
            args.source, max_cost=args.max_cost, known_products=known_products,
            last_good=last_good, full_read=args.full_read, paid_only=args.paid_only,
        ))
        validate_items(args.store, args.source, items, None)
        changes = save_products(db, BRANCH["label"], vendor_id, items, gaps)
        finish_run(db, run_id, products_seen=len(items), price_changes=changes)
        return 0
    except Exception as e:
        log.exception("[%s] run failed", BRANCH["label"])
        finish_run(db, run_id, error=str(e) or repr(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
