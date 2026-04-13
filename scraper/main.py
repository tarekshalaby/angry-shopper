"""
AngryShopper scraper — async Talabat grocery price scraper.

For each vendor → branch → category → subcategory (vendor carries it) → page:
  - Fetches all items from the list endpoint
  - If a product (slug + vendor) is new, fetches its image via the detail endpoint
  - Inserts the product into `products` (once ever per slug + vendor)
  - Upserts into `price_history` with the current run_id and stock_amount
    (ON CONFLICT DO NOTHING so a product appearing in multiple subcategories
    within the same run only gets one price_history row)

Every run is recorded in `scrape_runs` (started_at / finished_at / status).
The `current_prices` view always reflects the most recent scrape.

Usage:
    python scraper/main.py

Environment variables (from .env):
    SUPABASE_URL
    SUPABASE_KEY  ← service role key
"""

import asyncio
import logging
import os
import random
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

# ── config ────────────────────────────────────────────────────────────────────

SUPABASE_URL  = os.environ["SUPABASE_URL"]
SUPABASE_KEY  = os.environ["SUPABASE_KEY"]

BASE_URL      = "https://www.talabat.com/_next/data/manifests"
HEADERS       = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"}
REQUEST_DELAY = 0.75  # seconds between requests — tuned down from 1.5s; increase if 403s appear

# Optional: set WEBSHARE_API_KEY in .env to route through Webshare proxies.
# The scraper fetches the live proxy list at startup and rotates on failure.
WEBSHARE_API_KEY = os.environ.get("WEBSHARE_API_KEY")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── domain types ──────────────────────────────────────────────────────────────

@dataclass
class Vendor:
    id: str
    name: str
    slug: str


@dataclass
class Branch:
    id: str
    vendor_id: str
    name: str
    talabat_branch_id: str
    branch_slug: str


@dataclass
class Category:
    id: str
    name: str
    slug: str
    scrape: bool


@dataclass
class Subcategory:
    id: str
    category_id: str
    name: str
    slug: str


# ── Talabat API ───────────────────────────────────────────────────────────────

async def fetch_items_page(
    client: httpx.AsyncClient,
    branch: Branch,
    category: Category,
    subcategory: Subcategory,
    page: int,
) -> dict[str, Any]:
    """Fetch one page of items for a subcategory."""
    params = {
        "aid":              "8208",
        "countrySlug":      "egypt",
        "vertical":         "grocery",
        "branchId":         branch.talabat_branch_id,
        "branchSlug":       branch.branch_slug,
        "categorySlug":     category.slug,
        "subCategorySlug":  subcategory.slug,
        "page":             str(page),
    }
    resp = await client.get(f"{BASE_URL}/grocery-items.json", params=params, headers=HEADERS)
    resp.raise_for_status()
    return resp.json()


async def fetch_item_detail(
    client: httpx.AsyncClient,
    branch: Branch,
    item_slug: str,
    item_sku: str,
) -> str | None:
    """Fetch the detail endpoint for one item and return its image URL, or None."""
    params = {
        "aid":         "8208",
        "countrySlug": "egypt",
        "vertical":    "grocery",
        "branchId":    branch.talabat_branch_id,
        "branchSlug":  branch.branch_slug,
        "itemSlug":    item_slug,
        "itemSku":     item_sku,
    }
    try:
        resp = await client.get(f"{BASE_URL}/grocery-item.json", params=params, headers=HEADERS)
        resp.raise_for_status()
        data = resp.json()
        return data["pageProps"]["initialState"]["item"].get("image")
    except Exception as exc:
        log.warning("detail fetch failed for slug=%s sku=%s: %s", item_slug, item_sku, exc)
        return None


# ── database helpers ──────────────────────────────────────────────────────────

def create_scrape_run(db: Client) -> str:
    """Insert a new scrape_runs row and return its UUID."""
    result = db.table("scrape_runs").insert({"status": "running"}).execute()
    return result.data[0]["id"]


def finish_scrape_run(db: Client, run_id: str, status: str) -> None:
    """Mark a scrape run as done or error."""
    db.table("scrape_runs").update(
        {
            "status":      status,
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("id", run_id).execute()


def load_vendors(db: Client) -> list[Vendor]:
    rows = db.table("vendors").select("*").execute().data
    return [Vendor(**r) for r in rows]


def load_branches(db: Client, vendor_id: str) -> list[Branch]:
    rows = (
        db.table("branches")
        .select("*")
        .eq("vendor_id", vendor_id)
        .execute()
        .data
    )
    return [Branch(**r) for r in rows]


def load_categories(db: Client) -> list[Category]:
    rows = (
        db.table("categories")
        .select("*")
        .eq("scrape", True)
        .execute()
        .data
    )
    return [Category(**r) for r in rows]


def load_all_subcategories(db: Client) -> dict[str, list[Subcategory]]:
    """Load every subcategory and return them grouped by category_id.

    Called once per run — avoids one DB round-trip per category per vendor.
    """
    rows = db.table("subcategories").select("*").execute().data
    grouped: dict[str, list[Subcategory]] = {}
    for r in rows:
        sub = Subcategory(
            id=r["id"], category_id=r["category_id"],
            name=r["name"], slug=r["slug"],
        )
        grouped.setdefault(r["category_id"], []).append(sub)
    return grouped


def load_vendor_subcategory_ids(db: Client, vendor_id: str) -> set[str]:
    """Return the set of subcategory UUIDs that this vendor carries."""
    rows = (
        db.table("subcategory_vendors")
        .select("subcategory_id")
        .eq("vendor_id", vendor_id)
        .execute()
        .data
    )
    return {r["subcategory_id"] for r in rows}


def load_known_products(db: Client, vendor_id: str) -> dict[str, str]:
    """Load all known products for a vendor into memory.

    Returns {slug: product_uuid}. Called once per vendor so that per-item
    existence checks hit a dict instead of Supabase — eliminates the biggest
    bottleneck (one round-trip per item per page).
    """
    rows = (
        db.table("products")
        .select("id,slug")
        .eq("vendor_id", vendor_id)
        .execute()
        .data
    )
    return {r["slug"]: r["id"] for r in rows}


def insert_product(
    db: Client,
    item: dict[str, Any],
    vendor: Vendor,
    branch: Branch,
    subcategory: Subcategory,
    image_url: str | None,
) -> str:
    """Insert a new product row and return its UUID."""
    result = (
        db.table("products")
        .insert(
            {
                "sku":            str(item["sku"]),
                "title":          item.get("title", ""),
                "slug":           item.get("slug", ""),
                "description":    item.get("description"),
                "image_url":      image_url,
                "vendor_id":      vendor.id,
                "branch_id":      branch.id,
                "subcategory_id": subcategory.id,
            }
        )
        .execute()
    )
    return result.data[0]["id"]


def record_price(
    db: Client,
    product_id: str,
    vendor_id: str,
    item: dict[str, Any],
    run_id: str,
) -> None:
    """Upsert one price_history row for this product + vendor + run.

    ON CONFLICT DO NOTHING (ignore_duplicates=True) means if the same product
    appears in multiple subcategories within the same run, only the first
    encounter is recorded — no duplicate rows, no errors.
    """
    db.table("price_history").upsert(
        {
            "product_id":     product_id,
            "vendor_id":      vendor_id,
            "price":          item.get("price"),
            "original_price": item.get("originalPrice"),
            "discount":       item.get("discount"),
            "discount_pct":   item.get("discountPercentage"),
            "stock_amount":   item.get("stockAmount"),
            "run_id":         run_id,
        },
        on_conflict="product_id,vendor_id,run_id",
        ignore_duplicates=True,
    ).execute()


# ── proxy helpers ─────────────────────────────────────────────────────────────

def fetch_proxy_list() -> list[str]:
    """Fetch all active proxies from Webshare and return as proxy URLs.

    Returns an empty list when WEBSHARE_API_KEY is not set (direct connection).
    """
    if not WEBSHARE_API_KEY:
        return []
    try:
        resp = httpx.get(
            "https://proxy.webshare.io/api/v2/proxy/list/",
            params={"mode": "direct", "page_size": 100},
            headers={"Authorization": f"Token {WEBSHARE_API_KEY}"},
            timeout=15.0,
        )
        resp.raise_for_status()
        proxies = [
            f"http://{p['username']}:{p['password']}@{p['proxy_address']}:{p['port']}"
            for p in resp.json()["results"]
        ]
        log.info("Loaded %d Webshare proxies", len(proxies))
        return proxies
    except Exception as exc:
        log.warning("Could not fetch Webshare proxy list: %s — running direct", exc)
        return []


def make_client(proxy: str | None) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30.0, proxy=proxy)


# ── core scrape loop ──────────────────────────────────────────────────────────

async def scrape_subcategory(
    client: httpx.AsyncClient,
    db: Client,
    vendor: Vendor,
    branch: Branch,
    category: Category,
    subcategory: Subcategory,
    run_id: str,
    known_products: dict[str, str],
) -> None:
    prefix = f"[{vendor.name} → {branch.name} → {category.name} → {subcategory.name}]"

    # ── page 1 (also reveals total page count) ────────────────────────────
    try:
        await asyncio.sleep(REQUEST_DELAY)
        data = await fetch_items_page(client, branch, category, subcategory, page=1)
    except Exception as exc:
        log.error("%s page 1 failed: %s", prefix, exc)
        return

    items_data = data.get("pageProps", {}).get("initialState", {}).get("itemsData", {})
    page_count = items_data.get("pageCount", 1)
    items      = items_data.get("items", [])

    if not items and page_count == 0:
        return

    log.info("%s page 1/%d — %d items", prefix, page_count, len(items))
    await _process_items(client, db, vendor, branch, subcategory, items, prefix, run_id, known_products)

    # ── remaining pages ────────────────────────────────────────────────────
    for page in range(2, page_count + 1):
        try:
            await asyncio.sleep(REQUEST_DELAY)
            data = await fetch_items_page(client, branch, category, subcategory, page=page)
        except Exception as exc:
            log.error("%s page %d/%d failed: %s", prefix, page, page_count, exc)
            continue

        items = (
            data.get("pageProps", {})
            .get("initialState", {})
            .get("itemsData", {})
            .get("items", [])
        )
        log.info("%s page %d/%d — %d items", prefix, page, page_count, len(items))
        await _process_items(client, db, vendor, branch, subcategory, items, prefix, run_id, known_products)


async def _process_items(
    client: httpx.AsyncClient,
    db: Client,
    vendor: Vendor,
    branch: Branch,
    subcategory: Subcategory,
    items: list[dict[str, Any]],
    prefix: str,
    run_id: str,
    known_products: dict[str, str],  # slug → product_uuid, mutated in place
) -> None:
    price_batch: list[dict[str, Any]] = []

    for item in items:
        sku  = str(item.get("sku", ""))
        slug = item.get("slug", "")

        if not slug:
            log.warning("%s item missing slug, skipping: %s", prefix, item.get("title"))
            continue

        try:
            product_id = known_products.get(slug)

            if product_id is None:
                # New product — fetch image then insert
                await asyncio.sleep(REQUEST_DELAY)
                image_url  = await fetch_item_detail(client, branch, slug, sku)
                product_id = insert_product(db, item, vendor, branch, subcategory, image_url)
                known_products[slug] = product_id  # cache it
                log.info("%s  + new product: %s (slug=%s)", prefix, item.get("title"), slug)

            price_batch.append({
                "product_id":     product_id,
                "vendor_id":      vendor.id,
                "price":          item.get("price"),
                "original_price": item.get("originalPrice"),
                "discount":       item.get("discount"),
                "discount_pct":   item.get("discountPercentage"),
                "stock_amount":   item.get("stockAmount"),
                "run_id":         run_id,
            })

        except Exception as exc:
            log.error("%s  error on slug=%s sku=%s: %s", prefix, slug, sku, exc)
            continue

    # Batch-insert all price rows for this page in one request
    if price_batch:
        try:
            db.table("price_history").upsert(
                price_batch,
                on_conflict="product_id,vendor_id,run_id",
                ignore_duplicates=True,
            ).execute()
        except Exception as exc:
            log.error("%s  price batch insert failed: %s", prefix, exc)


# ── orchestration ─────────────────────────────────────────────────────────────

async def run(db: Client) -> None:
    run_id = create_scrape_run(db)
    log.info("Scrape run %s started", run_id)

    try:
        vendors    = load_vendors(db)
        categories = load_categories(db)

        # Preload all subcategories once — grouped by category_id
        subcats_by_cat = load_all_subcategories(db)

        log.info(
            "Loaded %d vendors, %d scrapeable categories",
            len(vendors), len(categories),
        )

        proxies = fetch_proxy_list()
        # Shuffle so concurrent runs don't all hit the same proxy first
        random.shuffle(proxies)

        for vendor_idx, vendor in enumerate(vendors):
            # Each vendor gets a different proxy (round-robin)
            proxy = proxies[vendor_idx % len(proxies)] if proxies else None
            if proxy:
                log.info("%s — using proxy %s", vendor.name, proxy.split("@")[-1])

            async with make_client(proxy) as client:
                branches = load_branches(db, vendor.id)
                if not branches:
                    log.warning("No branches for vendor %s, skipping", vendor.name)
                    continue

                # Only scrape subcategories this vendor actually carries
                vendor_sub_ids = load_vendor_subcategory_ids(db, vendor.id)
                log.info(
                    "%s — %d subcategories in scope",
                    vendor.name, len(vendor_sub_ids),
                )

                # Load all known products for this vendor into memory once.
                # Per-item DB lookups were the main runtime bottleneck.
                known_products = load_known_products(db, vendor.id)
                log.info("%s — %d products already in DB", vendor.name, len(known_products))

                for branch in branches:
                    for category in categories:
                        subcategories = [
                            s for s in subcats_by_cat.get(category.id, [])
                            if s.id in vendor_sub_ids
                        ]
                        for subcategory in subcategories:
                            await scrape_subcategory(
                                client, db, vendor, branch,
                                category, subcategory, run_id,
                                known_products,
                            )

        finish_scrape_run(db, run_id, "done")
        log.info("Scrape run %s finished successfully", run_id)

    except Exception as exc:
        finish_scrape_run(db, run_id, "error")
        log.error("Scrape run %s failed: %s", run_id, exc)
        raise


# ── entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    db = create_client(SUPABASE_URL, SUPABASE_KEY)
    asyncio.run(run(db))


if __name__ == "__main__":
    main()
