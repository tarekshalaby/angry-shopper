"""
Oscar scraper — Oscar Grand Stores' catalogue from the JSON API its app uses.

Oscar's website (oscarstores.com) has an expired certificate, but its app reads plain JSON
from the same server, with no login:

    POST {BASE}/LoadConfig/{APP_KEY}/{session}            → the 25 top-level categories (EC_Menu)
    POST {BASE}/CatalogSubs/{APP_KEY}                     → a category's sub-category tree
    POST {BASE}/GetProductsPaginationNew/{APP_KEY}/{session}
                                                          → one page of a category's products

APP_KEY is the fixed key built into the app (branches.py uses it too). An app update can change
it: 1.5.0 (9 Dec 2026) did, and the server then answers the calls above made with the old key
with HTTP 500 {"ErrorCode":"E0002"}. CLAUDE.md says how to read the new one.
{session} is an "APP-<uuid>" the app makes up on first launch, so we make up our own per run.
Prices are chain-wide (every branch returns the same prices; only stock differs), so we ask
without a branch. Product photos are named
after the product's barcode, which is how Oscar is matched to the other stores.
Requests identify themselves honestly.

Usage:
    python scraper/oscar.py [--dry-run] [--max-shelves N]
"""

import argparse
import asyncio
import logging
import os
import re
import sys
import uuid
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
log = logging.getLogger("oscar")
logging.getLogger("httpx").setLevel(logging.WARNING)

BASE = "http://92.205.179.211:777/api/service/new"
APP_KEY = "g2r7m1x4v5k9t3n8w0q6s2b4z8"
PAGE_SIZE = 100
REQUEST_DELAY = 1.5
MAX_RETRIES = 3
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
    "Content-Type": "application/json",
}
# Promotional collections: their products also sit in real categories, so they're read last
# (a product keeps the first, real category it was seen in).
PROMO_RE = re.compile(r"christmas|new products|stock up|new arrival|offers?|ramadan|eid", re.I)
IMAGE_BARCODE = re.compile(r"/(\d{8,14})\.\w+$")


def valid_gtin(code: str) -> bool:
    """EAN-8/UPC-A/EAN-13/GTIN-14 with a correct check digit; not an in-store code (prefix 2)."""
    if not code.isdigit() or len(code) not in (8, 12, 13, 14):
        return False
    if len(code) == 13 and code.startswith("2"):
        return False
    digits = [int(c) for c in code]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def barcode_from_image(url: str | None) -> str | None:
    m = IMAGE_BARCODE.search(url or "")
    if not m:
        return None
    code = m.group(1)
    code = code.zfill(13) if len(code) == 12 else code
    return code if valid_gtin(code) else None


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_item(item: dict[str, Any], category: str, subcategory: str) -> dict[str, Any] | None:
    try:
        price = float(item["Price"])
        sale = float(item.get("SalePrice") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    title = clean(item.get("OnlineNameEnglish"))
    if price <= 0 or not item.get("ItemCode") or not title or item.get("OnlineDisabled"):
        return None
    if (item.get("UOM") or "").upper() == "KG" and not re.search(r"\bk(?:g|ilo)\b", title, re.I):
        title += " (per kg)"
    current = sale if 0 < sale < price else price
    image = item.get("Picture") or None
    return {
        "sku": str(item["ItemCode"]),
        "barcode": barcode_from_image(image),
        "title": title,
        "brand": None,
        "category": category,
        "subcategory": subcategory,
        "url": None,                       # the website's certificate has expired; no page to link to
        "image_url": image,
        "price": round(current, 2),
        "original_price": round(price, 2),
        "in_stock": (item.get("Stock") or 0) > 0,
    }


async def post(client: httpx.AsyncClient, path: str, body: dict[str, Any]) -> Any:
    for attempt in range(1, MAX_RETRIES + 1):
        await asyncio.sleep(REQUEST_DELAY)
        try:
            r = await client.post(f"{BASE}/{path}", json=body)
            r.raise_for_status()
            if "json" not in r.headers.get("content-type", ""):
                raise RuntimeError(f"not JSON ({r.headers.get('content-type')})")
            return r.json()
        except (httpx.HTTPError, ValueError, RuntimeError) as e:
            if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (401, 403):
                raise RuntimeError(f"Oscar refused the request ({e.response.status_code})") from e
            if attempt == MAX_RETRIES:
                raise
            log.warning("[OSCAR] %s failed (%s), retry %d", path.split("/")[0], e, attempt)
            await asyncio.sleep(5 * attempt)
    raise AssertionError("unreachable")


def leaves(nodes: list[dict[str, Any]], path: list[str]) -> list[tuple[list[str], str]]:
    """(name path, code) of every category with no sub-categories."""
    out: list[tuple[list[str], str]] = []
    for n in nodes:
        name = clean(n.get("EnglishName"))
        subs = n.get("Subs") or []
        if subs:
            out.extend(leaves(subs, path + [name]))
        elif n.get("Code"):
            out.append((path + [name], str(n["Code"])))
    return out


async def fetch_all(max_shelves: int | None = None) -> tuple[list[dict[str, Any]], Gaps]:
    products: dict[str, dict[str, Any]] = {}
    gaps = Gaps()
    session = f"APP-{uuid.uuid4()}"
    async with httpx.AsyncClient(headers=HEADERS, timeout=60, follow_redirects=False) as client:
        await robots.check(client, f"{BASE}/LoadConfig", f"{BASE}/CatalogSubs", f"{BASE}/GetProductsPaginationNew", pace=REQUEST_DELAY)
        config = await post(client, f"LoadConfig/{APP_KEY}/{session}",
                            {"Email": "", "regionCode": "", "storeCode": ""})
        tops = sorted(config.get("EC_Menu") or [], key=lambda c: bool(PROMO_RE.search(c.get("EnglishName") or "")))
        shelves: list[tuple[list[str], str]] = []
        for top in tops:
            name = clean(top.get("EnglishName"))
            try:
                subs = (await post(client, f"CatalogSubs/{APP_KEY}", {
                    "catalogCode": str(top["Code"]), "storeCode": "", "regionCode": "",
                    "orderBySectionOrder": True,
                })).get("Subs") or []
                gaps.read()
            except Exception as e:
                gaps.missed(f"OSCAR → {name}, sub-categories", e)
                subs = []
            shelves.extend(leaves(subs, [name]) if subs else [([name], str(top["Code"]))])
        log.info("[OSCAR] %d categories, %d shelves", len(tops), len(shelves))
        if max_shelves:
            shelves = shelves[:max_shelves]

        for i, (path, code) in enumerate(shelves, 1):
            label = " → ".join(path)
            page, pages, count = 1, 1, 0
            while page <= pages:
                try:
                    data = await post(client, f"GetProductsPaginationNew/{APP_KEY}/{session}", {
                        "email": "", "search": "no", "page": page, "pageSize": PAGE_SIZE,
                        "storeCode": "", "regionCode": "", "sortNum": 0, "menucode": code,
                    })
                except RuntimeError as e:
                    if "refused" in str(e):
                        raise
                    gaps.missed(f"OSCAR → {label}, page {page}", e)
                    break
                except Exception as e:
                    gaps.missed(f"OSCAR → {label}, page {page}", e)
                    break
                gaps.read()
                pages = int((data.get("Pagination_Data") or {}).get("TotalPages") or 0)
                items = data.get("Products") or []
                for item in items:
                    parsed = parse_item(item, path[0], path[-1])
                    if parsed:
                        products.setdefault(parsed["sku"], parsed)
                count += len(items)
                log.info("[OSCAR → %s] page %d/%d — %d items", label, page, max(pages, 1), len(items))
                page += 1
            if i % 25 == 0:
                log.info("[OSCAR] %d/%d shelves, %d products so far", i, len(shelves), len(products))

    log.info("[OSCAR] fetched %d products", len(products))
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
        with_barcode = sum(1 for p in items if p["barcode"])
        log.info("[OSCAR] %d of %d have a barcode", with_barcode, len(items))
        return 0 if items else 1

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    vendor_id = db.table("vendors").select("id").eq("slug", "oscar").single().execute().data["id"]
    run_id = start_run(db, vendor_id)
    try:
        items, gaps = asyncio.run(fetch_all())
        if not items:
            raise RuntimeError("no products fetched")
        changes = save_products(db, "OSCAR", vendor_id, items, gaps)
        finish_run(db, run_id, products_seen=len(items), price_changes=changes)
        return 0
    except Exception as e:
        log.exception("[OSCAR] run failed")
        finish_run(db, run_id, error=str(e) or repr(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
