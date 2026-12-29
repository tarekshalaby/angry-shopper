"""
Metro Egypt scraper — metro-markets.com server-rendered category pages.

Without a branch, Metro lists every product it carries anywhere. With a branch chosen (a session
cookie set by POST /choose-my-branch2) it lists only what that branch has, at the same prices. So
after the full catalogue we crawl each branch that serves one of our neighbourhoods (the
`branches` table, filled by branches.py) and record products.branch_mask: bit i = the branch with
bit i lists it. A product counts as in stock when at least one of those branches has it. Crawling
every branch takes over 3 hours, so each run crawls the next few (see BRANCHES_PER_RUN) and keeps the
stored stock for the others; prices come from the full catalogue every run.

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
import time
from typing import Any

import httpx
from dotenv import load_dotenv
from supabase import create_client

import robots
from bot import USER_AGENT
from gaps import SITE_IS_DOWN, Gaps
from store_db import fetch_all as fetch_rows, finish_run, save_products, start_run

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
MAX_RETRIES = 5
TIMEOUT = 60      # Metro sometimes takes over 30 s to answer
HEADERS = {
    "User-Agent": USER_AGENT,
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
            log.warning("[METRO] %s page %d failed (%r), retry %d", url, page, e, attempt)
            await asyncio.sleep(5 * attempt)
    raise AssertionError("unreachable")


async def crawl(client: httpx.AsyncClient, products: dict[str, dict[str, Any]], deadline: float,
                branch: str | None = None) -> Gaps:
    """Every category, every page, into products (first sighting wins)."""
    label = f"METRO {branch}" if branch else "METRO"
    gaps = Gaps()
    for cat_id, category in CATEGORIES.items():
        url = f"{BASE_URL}/categoryl1/x/{cat_id}"
        page, last_page = 1, 1
        while page <= last_page:
            if time.monotonic() > deadline:
                raise RuntimeError("out of time")
            try:
                items, last_page = parse_page(await fetch(client, url, page), category)
            except Exception as e:
                if branch:
                    raise   # a gap in a branch crawl would mark products out of stock there
                gaps.missed(f"{label} → {category} ({cat_id}), page {page}", e)
            else:
                gaps.read()
                for item in items:
                    products.setdefault(item["sku"], item)
                log.info("[%s → %s (%d)] page %d/%d — %d items", label, category, cat_id, page, last_page, len(items))
            page += 1
    return gaps


async def choose_branch(client: httpx.AsyncClient, branch_id: str) -> None:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            await asyncio.sleep(REQUEST_DELAY)
            page = (await client.get(f"{BASE_URL}/select-my-branch")).text
            m = re.search(r'name="_token" value="([^"]+)"', page)
            if not m:
                raise RuntimeError("Metro branch page has no form token")
            await asyncio.sleep(REQUEST_DELAY)
            r = await client.post(f"{BASE_URL}/choose-my-branch2",
                                  data={"_token": m.group(1), "override": "1", "branchId": branch_id})
            r.raise_for_status()
            return
        except (httpx.HTTPError, RuntimeError) as e:
            if attempt == MAX_RETRIES:
                raise
            log.warning("[METRO] choosing branch %s failed (%r), retry %d", branch_id, e, attempt)
            await asyncio.sleep(5 * attempt)


# Metro gets 140 minutes in all: the job stops everything after 180, and must still build the catalogue.
# Each branch takes ~9 minutes to crawl, and there are ~21, so each run crawls as many as fit (at most
# 10), starting where the rotation says, and keeps the last known stock for the rest. Twice a day,
# every branch is refreshed about once a day.
MINUTES = 140
MINUTES_PER_BRANCH = 10
BRANCHES_PER_RUN = 10


def rotation(branches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The branches in this run's order: each half-day slot starts BRANCHES_PER_RUN further on."""
    if not branches:
        return []
    start = (int(time.time() // 43_200) * BRANCHES_PER_RUN) % len(branches)
    return branches[start:] + branches[:start]


async def crawl_branch(b: dict[str, Any], catalogue_size: int, deadline: float) -> dict[str, dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    # A fresh session per branch: the chosen branch lives in the session cookie.
    async with httpx.AsyncClient(headers=HEADERS, timeout=TIMEOUT, follow_redirects=True) as client:
        await choose_branch(client, b["code"])
        await crawl(client, seen, deadline, b["name"])
    # Choosing a branch that didn't take would show the whole catalogue; an empty listing is a
    # branch that isn't selling online right now (Roxi, Nov 2026), so nothing is in stock there.
    if len(seen) >= catalogue_size:
        raise RuntimeError(f'branch {b["name"]} lists the whole catalogue; branch choice failed?')
    if not seen:
        log.warning("[METRO] branch %s lists no products; counting nothing in stock there", b["name"])
    return seen


async def fetch_all(branches: list[dict[str, Any]] | None = None,
                    old_masks: dict[str, int] | None = None) -> tuple[list[dict[str, Any]], Gaps]:
    """
    The whole catalogue, and with branches, each product's branch_mask: bits of the branches crawled
    this run come from what they list now, the other bits from old_masks (the stored masks).
    """
    products: dict[str, dict[str, Any]] = {}
    deadline = time.monotonic() + MINUTES * 60
    async with httpx.AsyncClient(headers=HEADERS, timeout=TIMEOUT, follow_redirects=True) as client:
        await robots.check(client, f"{BASE_URL}/categoryl1/x/1?page=2", f"{BASE_URL}/select-my-branch",
                           f"{BASE_URL}/choose-my-branch2", pace=REQUEST_DELAY)
        gaps = await crawl(client, products, deadline)
    log.info("[METRO] fetched %d products", len(products))
    if not branches:
        return list(products.values()), gaps

    crawled_bits = 0
    failed_in_a_row = 0
    found: dict[str, int] = {}
    done: list[str] = []
    for b in rotation(branches)[:BRANCHES_PER_RUN]:
        if time.monotonic() > deadline - MINUTES_PER_BRANCH * 60:
            log.info("[METRO] branch time is up; the rest keep their last known stock")
            break
        try:
            seen = await crawl_branch(b, len(products), deadline)
        except Exception as e:
            # A partial crawl would mark products out of stock there: keep the old stock instead.
            log.error("[METRO] branch %s failed, keeping its last known stock: %r", b["name"], e)
            failed_in_a_row += 1
            if failed_in_a_row == SITE_IS_DOWN:
                log.error("[METRO] %d branches in a row failed, so the site must be down; the rest keep theirs too",
                          SITE_IS_DOWN)
                break
            continue
        failed_in_a_row = 0
        crawled_bits |= 1 << b["bit"]
        done.append(b["name"])
        for sku, item in seen.items():
            found[sku] = found.get(sku, 0) | (1 << b["bit"])
            products.setdefault(sku, item)
        log.info("[METRO] branch %s: %d products", b["name"], len(seen))

    old_masks = old_masks or {}
    if not crawled_bits and not any(old_masks.values()):
        # No branch's stock known at all (every crawl failed before any succeeded): leave branch
        # stock unset, which the site reads as "wherever Metro delivers", rather than mark
        # everything out of stock.
        log.error("[METRO] no branch stock known; leaving stock per branch unset this run")
        return list(products.values()), gaps
    for sku, p in products.items():
        p["branch_mask"] = (old_masks.get(sku, 0) & ~crawled_bits) | found.get(sku, 0)
        p["in_stock"] = p["branch_mask"] != 0
    log.info("[METRO] crawled %d of %d branches (%s); %d of %d products at one of them",
             len(done), len(branches), ", ".join(done) or "none",
             sum(1 for p in products.values() if p["in_stock"]), len(products))
    return list(products.values()), gaps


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

    old_masks = {r["sku"]: r["branch_mask"] or 0
                 for r in fetch_rows(db, "products", "id,sku,branch_mask", vendor_id=("eq", vendor_id))}

    if args.dry_run:
        items, _ = asyncio.run(fetch_all(branches, old_masks))
        log.info("[METRO] dry run: %d products, %d in stock", len(items), sum(1 for i in items if i.get("in_stock")))
        return 0

    run_id = start_run(db, vendor_id)
    try:
        items, gaps = asyncio.run(fetch_all(branches, old_masks))
        if not items:
            raise RuntimeError("no products fetched")
        changes = save_products(db, "METRO", vendor_id, items, gaps)
        finish_run(db, run_id, products_seen=len(items), price_changes=changes)
        return 0
    except Exception as e:
        log.exception("[METRO] run failed")
        finish_run(db, run_id, error=str(e) or repr(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
