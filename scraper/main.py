"""
AngryShopper scraper — async Talabat grocery price scraper.

For each vendor → branch → category → subcategory → page:
  - Fetches all items from the list endpoint
  - If a product (sku + vendor) is new, fetches its image from the detail endpoint
  - Inserts the product into `products` (if new)
  - Always inserts a row into `price_history`

Usage:
    python scraper/main.py

Environment variables (from .env):
    SUPABASE_URL
    SUPABASE_KEY  ← service role key
"""

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Any

import httpx
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

# ── config ────────────────────────────────────────────────────────────────────

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]

BASE_URL  = "https://www.talabat.com/_next/data/manifests"
HEADERS   = {"User-Agent": "Mozilla/5.0"}
REQUEST_DELAY = 1.5  # seconds between every HTTP request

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
    """Fetch one page of items for a subcategory. Returns the raw API response."""
    params = {
        "aid": "8208",
        "countrySlug": "egypt",
        "vertical": "grocery",
        "branchId": branch.talabat_branch_id,
        "branchSlug": branch.branch_slug,
        "categorySlug": category.slug,
        "subCategorySlug": subcategory.slug,
        "page": str(page),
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
    """Fetch the detail page for one item and return its image URL, or None on failure."""
    params = {
        "aid": "8208",
        "countrySlug": "egypt",
        "vertical": "grocery",
        "branchId": branch.talabat_branch_id,
        "branchSlug": branch.branch_slug,
        "itemSlug": item_slug,
        "itemSku": item_sku,
    }
    try:
        resp = await client.get(f"{BASE_URL}/grocery-item.json", params=params, headers=HEADERS)
        resp.raise_for_status()
        data = resp.json()
        return data["pageProps"]["initialState"]["item"].get("image")
    except Exception as exc:
        log.warning("  detail fetch failed for sku=%s: %s", item_sku, exc)
        return None


# ── database helpers ──────────────────────────────────────────────────────────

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


def load_subcategories(db: Client, category_id: str) -> list[Subcategory]:
    rows = (
        db.table("subcategories")
        .select("*")
        .eq("category_id", category_id)
        .execute()
        .data
    )
    return [Subcategory(**r) for r in rows]


def product_exists(db: Client, slug: str, vendor_id: str) -> str | None:
    """Return the product's UUID if it already exists, else None.

    Keyed on (slug, vendor_id) — not SKU — because the same physical product
    has different SKUs across vendors but always shares the same slug.
    """
    rows = (
        db.table("products")
        .select("id")
        .eq("slug", slug)
        .eq("vendor_id", vendor_id)
        .limit(1)
        .execute()
        .data
    )
    return rows[0]["id"] if rows else None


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


def insert_price_history(
    db: Client,
    product_id: str,
    vendor_id: str,
    item: dict[str, Any],
) -> None:
    """Always insert a price_history row — never update in place."""
    db.table("price_history").insert(
        {
            "product_id":     product_id,
            "vendor_id":      vendor_id,
            "price":          item.get("price"),
            "original_price": item.get("originalPrice"),
            "discount":       item.get("discount"),
            "discount_pct":   item.get("discountPercentage"),
        }
    ).execute()


# ── core scrape loop ──────────────────────────────────────────────────────────

async def scrape_subcategory(
    client: httpx.AsyncClient,
    db: Client,
    vendor: Vendor,
    branch: Branch,
    category: Category,
    subcategory: Subcategory,
) -> None:
    prefix = f"[{vendor.name} → {branch.name} → {category.name} → {subcategory.name}]"

    # ── page 1 (also tells us total page count) ────────────────────────────
    try:
        await asyncio.sleep(REQUEST_DELAY)
        data = await fetch_items_page(client, branch, category, subcategory, page=1)
    except Exception as exc:
        log.error("%s page 1 failed: %s", prefix, exc)
        return

    items_data = data.get("pageProps", {}).get("initialState", {}).get("itemsData", {})
    page_count = items_data.get("pageCount", 1)
    items      = items_data.get("items", [])

    log.info("%s page 1/%d — %d items", prefix, page_count, len(items))
    await _process_items(client, db, vendor, branch, subcategory, items, prefix)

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
        await _process_items(client, db, vendor, branch, subcategory, items, prefix)


async def _process_items(
    client: httpx.AsyncClient,
    db: Client,
    vendor: Vendor,
    branch: Branch,
    subcategory: Subcategory,
    items: list[dict[str, Any]],
    prefix: str,
) -> None:
    for item in items:
        sku = str(item.get("sku", ""))
        if not sku:
            log.warning("%s item missing sku, skipping: %s", prefix, item.get("title"))
            continue

        try:
            slug = item.get("slug", "")
            if not slug:
                log.warning("%s item missing slug, skipping: %s", prefix, item.get("title"))
                continue

            product_id = product_exists(db, slug, vendor.id)

            if product_id is None:
                # New product — fetch image then insert
                await asyncio.sleep(REQUEST_DELAY)
                image_url = await fetch_item_detail(client, branch, slug, sku)
                product_id = insert_product(db, item, vendor, branch, subcategory, image_url)
                log.info("%s  + new product: %s (slug=%s)", prefix, item.get("title"), slug)

            insert_price_history(db, product_id, vendor.id, item)

        except Exception as exc:
            log.error("%s  error on slug=%s sku=%s: %s", prefix, item.get("slug"), sku, exc)
            continue


async def run(db: Client) -> None:
    vendors    = load_vendors(db)
    categories = load_categories(db)

    log.info("Loaded %d vendors, %d scrapeable categories", len(vendors), len(categories))

    async with httpx.AsyncClient(timeout=30.0) as client:
        for vendor in vendors:
            branches = load_branches(db, vendor.id)
            if not branches:
                log.warning("No branches for vendor %s, skipping", vendor.name)
                continue

            for branch in branches:
                for category in categories:
                    subcategories = load_subcategories(db, category.id)
                    if not subcategories:
                        continue

                    for subcategory in subcategories:
                        await scrape_subcategory(
                            client, db, vendor, branch, category, subcategory
                        )


# ── entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    db = create_client(SUPABASE_URL, SUPABASE_KEY)
    asyncio.run(run(db))


if __name__ == "__main__":
    main()
