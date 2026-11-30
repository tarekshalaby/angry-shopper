"""
Metro Egypt scraper — metro-markets.com server-rendered category pages.

Without a branch, Metro lists every product it carries anywhere. With a branch chosen (a session
cookie set by POST /choose-my-branch2) it lists only what that branch has, at the same prices. So
after the full catalogue we crawl each branch that serves one of our neighbourhoods (the
`branches` table, filled by branches.py) and record products.branch_mask: bit i = the branch with
bit i lists it. A product counts as in stock when at least one of those branches has it.

Usage:
    python scraper/metro.py [--dry-run]
"""

import argparse
import asyncio
import html
import logging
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
log = logging.getLogger("metro")
logging.getLogger("httpx").setLevel(logging.WARNING)

BASE_URL = "https://www.metro-markets.com"
REQUEST_DELAY = 1.5
MAX_RETRIES = 3
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

# Category IDs; the server resolves /categoryl1/x/{id} for ones not in the nav.
CATEGORIES: dict[int, str] = {
    1: "Fruits & Vegetables", 3: "Fruits & Vegetables", 4: "Household", 5: "Deli",
    6: "Dairy & Eggs", 8: "Beverages", 9: "Bakery", 10: "Frozen Food", 12: "Meat & Poultry",
    13: "Seafood", 14: "Food Cupboard", 15: "Food Cupboard", 16: "Food Cupboard", 17: "Pets",
    18: "Dairy & Eggs", 19: "Chips & Snacks", 20: "Chocolate & Sweets", 21: "Hot Drinks",
    22: "Beverages", 25: "Household", 26: "Household", 28: "Health & Beauty",
    39: "Metro Brand", 41: "Food Cupboard",
}

CARD_RE = re.compile(
    r'class="product-card card"\s+data-id="(\d+)"[^>]*>(.*?)(?=class="product-card card"|<footer|</main)',
    re.DOTALL,
)


def parse_page(page_html: str, category: str) -> tuple[list[dict[str, Any]], int]:
    last_page = max((int(p) for p in re.findall(r"[?&]page=(\d+)", page_html)), default=1)
    items: list[dict[str, Any]] = []
    for ext_id, card in CARD_RE.findall(page_html):
        url_m = re.search(r'href="(https://www\.metro-markets\.com/product/[^"]+)"', card)
        name_m = re.search(r"<h5>(.*?)</h5>", card, re.DOTALL)
        after_m = re.search(r'class="after"[^>]*>\s*([\d.]+)', card)
        before_m = re.search(r'class="before"[^>]*>\s*([\d.]+)', card)
        img_m = re.search(r'data-src="(https://metro-website-images\.s3[^"]+)"', card) or re.search(
            r"background-image:\s*url\(['\"]?(https://metro-website-images[^'\")]+)", card
        )
        if not (url_m and name_m and after_m):
            continue
        price = float(after_m.group(1))
        if price <= 0:
            continue
        original = float(before_m.group(1)) if before_m else price
        items.append({
            "sku": ext_id,
            "barcode": None,
            "title": html.unescape(re.sub(r"\s+", " ", name_m.group(1)).strip()),
            "brand": None,
            "category": category,
            "subcategory": None,
            "url": url_m.group(1),
            "image_url": img_m.group(1) if img_m else None,
            "price": round(price, 2),
            "original_price": round(max(original, price), 2),
            "in_stock": True,
        })
    return items, last_page


async def fetch(client: httpx.AsyncClient, url: str, page: int) -> str:
    for attempt in range(1, MAX_RETRIES + 1):
        await asyncio.sleep(REQUEST_DELAY)
        try:
            r = await client.get(url, params={"page": page} if page > 1 else None)
            r.raise_for_status()
            return r.text
        except httpx.HTTPError as e:
            if attempt == MAX_RETRIES:
                raise
            log.warning("[METRO] %s page %d failed (%s), retry %d", url, page, e, attempt)
            await asyncio.sleep(5 * attempt)
    raise AssertionError("unreachable")


async def crawl(client: httpx.AsyncClient, products: dict[str, dict[str, Any]], label: str = "METRO") -> None:
    """Every category, every page, into products (first sighting wins)."""
    for cat_id, category in CATEGORIES.items():
        url = f"{BASE_URL}/categoryl1/x/{cat_id}"
        page, last_page = 1, 1
        while page <= last_page:
            try:
                items, last_page = parse_page(await fetch(client, url, page), category)
            except Exception as e:
                if label != "METRO":
                    raise   # a gap in a branch crawl would mark products out of stock there
                log.error("[%s → %s (%d)] page %d failed: %s", label, category, cat_id, page, e)
                break
            for item in items:
                products.setdefault(item["sku"], item)
            log.info("[%s → %s (%d)] page %d/%d — %d items", label, category, cat_id, page, last_page, len(items))
            page += 1


async def choose_branch(client: httpx.AsyncClient, branch_id: str) -> None:
    await asyncio.sleep(REQUEST_DELAY)
    page = (await client.get(f"{BASE_URL}/select-my-branch")).text
    m = re.search(r'name="_token" value="([^"]+)"', page)
    if not m:
        raise RuntimeError("Metro branch page has no form token")
    await asyncio.sleep(REQUEST_DELAY)
    r = await client.post(f"{BASE_URL}/choose-my-branch2", data={"_token": m.group(1), "override": "1", "branchId": branch_id})
    r.raise_for_status()


async def fetch_all(branches: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    products: dict[str, dict[str, Any]] = {}
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        await crawl(client, products)
    log.info("[METRO] fetched %d products", len(products))
    if branches:
        masks: dict[str, int] = {}
        for b in branches:
            seen: dict[str, dict[str, Any]] = {}
            # A fresh session per branch: the chosen branch lives in the session cookie.
            async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
                await choose_branch(client, b["code"])
                await crawl(client, seen, f'METRO {b["name"]}')
            # Choosing a branch that didn't take would show the whole catalogue; an empty listing is
            # a branch that isn't selling online right now (Roxi, Nov 2026), so nothing is in stock there.
            if len(seen) >= len(products):
                raise RuntimeError(f'branch {b["name"]} lists the whole catalogue; branch choice failed?')
            if not seen:
                log.warning("[METRO] branch %s lists no products; counting nothing in stock there", b["name"])
            for sku, item in seen.items():
                masks[sku] = masks.get(sku, 0) | (1 << b["bit"])
                products.setdefault(sku, item)
            log.info("[METRO] branch %s: %d products", b["name"], len(seen))
        for sku, p in products.items():
            p["branch_mask"] = masks.get(sku, 0)
            p["in_stock"] = p["branch_mask"] != 0
        log.info("[METRO] %d of %d products at one of %d branches",
                 sum(1 for p in products.values() if p["in_stock"]), len(products), len(branches))
    return list(products.values())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-branches", action="store_true", help="skip the per-branch crawl")
    parser.add_argument("--max-branches", type=int, help="only crawl the first N branches (testing)")
    args = parser.parse_args()

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    vendor_id = db.table("vendors").select("id").eq("slug", "metro").single().execute().data["id"]
    branches = [] if args.no_branches else (
        db.table("branches").select("code,name,bit").eq("vendor_id", vendor_id).eq("active", True)
        .order("bit").execute().data)
    if args.max_branches:
        branches = branches[:args.max_branches]

    if args.dry_run:
        items = asyncio.run(fetch_all(branches))
        log.info("[METRO] dry run: %d products, %d in stock", len(items), sum(1 for i in items if i.get("in_stock")))
        return 0

    run_id = start_run(db, vendor_id)
    try:
        items = asyncio.run(fetch_all(branches))
        if not items:
            raise RuntimeError("no products fetched")
        changes = save_products(db, "METRO", vendor_id, items)
        finish_run(db, run_id, products_seen=len(items), price_changes=changes)
        return 0
    except Exception as e:
        log.exception("[METRO] run failed")
        finish_run(db, run_id, error=str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
