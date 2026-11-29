"""
Magento GraphQL scraper for Gourmet, Hyper One, Seoudi and Spinneys.

Every run upserts the current state of each product into `products` and writes a
`price_history` row only when a product is new or its price changed.

Usage:
    python scraper/magento.py                 # all Magento stores
    python scraper/magento.py gourmet seoudi  # selected stores
    python scraper/magento.py --dry-run       # fetch only, no DB writes
"""

import argparse
import asyncio
import logging
import os
import re
import sys
from dataclasses import dataclass
from typing import Any

import httpx
from dotenv import load_dotenv
from supabase import Client, create_client

from store_db import finish_run, save_products, start_run

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
REQUEST_DELAY = 1.5
PAGE_SIZE = 500
SEARCH_CAP = 10_000          # Magento/Elasticsearch result window
MAX_RETRIES = 4


@dataclass(frozen=True)
class Store:
    slug: str
    graphql_url: str
    product_url: str              # format string with {url_key} and {url_suffix}
    barcode_attr: str | None = None


STORES: dict[str, Store] = {
    s.slug: s
    for s in [
        Store("gourmet",  "https://gourmetegypt.com/graphql",
              "https://gourmetegypt.com/{url_key}"),
        Store("hyperone", "https://mcprod.hyperone.com.eg/graphql",
              "https://www.hyperone.com.eg/en/{url_key}{url_suffix}"),
        Store("seoudi",   "https://mcprod.seoudisupermarket.com/graphql",
              "https://seoudisupermarket.com/en/{url_key}{url_suffix}"),
        Store("spinneys", "https://mcprod.spinneys-egypt.com/graphql",
              "https://spinneys-egypt.com/en/product/{url_key}",
              barcode_attr="alternative_skus"),
    ]
}

ITEM_FIELDS = """
  sku name url_key url_suffix stock_status
  small_image { url }
  categories { name level url_path }
  price_range { minimum_price {
    regular_price { value }
    final_price { value }
  } }
"""
CUSTOM_ATTRS = (
    "custom_attributesV2 { items { code ... on AttributeValue { value } "
    "... on AttributeSelectedOptions { selected_options { label } } } }"
)


# ── parsing ───────────────────────────────────────────────────────────────────

BARCODE_RE = re.compile(r"\d{8,14}")


def as_barcode(value: str | None) -> str | None:
    """Return a GTIN if value looks like one; skip in-store codes (EAN-13 prefix 2)."""
    if not value:
        return None
    for part in re.split(r"[,\s]+", value.strip()):
        if BARCODE_RE.fullmatch(part) and not (len(part) == 13 and part.startswith("2")):
            return part.zfill(13) if len(part) == 12 else part
    return None


PROMO_RE = re.compile(
    r"deal|offer|christmas|anniversary|ramadan|eid|summer|school|campaign|discount|vip|launch|"
    r"bundle|partner|star product|thanksgiving|recipe|reward|gift|save more|bulk|new arrival|"
    r"friday|season|promo|sale|grab n go|seoudi products|ready to eat",
    re.I,
)


def category_path(categories: list[dict[str, Any]] | None) -> tuple[str | None, str | None]:
    """(top-level aisle, deepest category) of the product's deepest non-promotional category."""
    if not categories:
        return None, None
    names = {c["url_path"]: c["name"].strip() for c in categories if c.get("url_path")}
    for c in sorted(categories, key=lambda c: -(c.get("level") or 0)):
        root = names.get((c.get("url_path") or "").split("/")[0])
        if root and not PROMO_RE.search(root):
            leaf = c["name"].strip()
            return root, (leaf if leaf != root else None)
    return None, None


def parse_item(store: Store, item: dict[str, Any]) -> dict[str, Any] | None:
    try:
        mp = item["price_range"]["minimum_price"]
        price = float(mp["final_price"]["value"])
        regular = float(mp["regular_price"]["value"])
    except (KeyError, TypeError, ValueError):
        return None
    if price <= 0:
        return None

    barcode = as_barcode(item["sku"])
    brand: str | None = None
    if store.barcode_attr:
        attrs = {a["code"]: a for a in (item.get("custom_attributesV2") or {}).get("items", [])}
        barcode = as_barcode((attrs.get(store.barcode_attr) or {}).get("value")) or barcode
        options = (attrs.get("product_brand_id") or {}).get("selected_options") or []
        brand = options[0]["label"].strip() if options else None

    image = (item.get("small_image") or {}).get("url") or None
    if image and "placeholder" in image:
        image = None
    category, subcategory = category_path(item.get("categories"))

    return {
        "sku": item["sku"],
        "barcode": barcode,
        "title": item["name"].strip(),
        "brand": brand,
        "category": category,
        "subcategory": subcategory,
        "url": store.product_url.format(url_key=item["url_key"], url_suffix=item.get("url_suffix") or "")
               if item.get("url_key") else None,
        "image_url": image,
        "price": round(price, 2),
        "original_price": round(max(regular, price), 2),
        "in_stock": item.get("stock_status") == "IN_STOCK",
    }


# ── fetching ──────────────────────────────────────────────────────────────────

async def gql(client: httpx.AsyncClient, store: Store, query: str) -> dict[str, Any]:
    for attempt in range(1, MAX_RETRIES + 1):
        await asyncio.sleep(REQUEST_DELAY)
        try:
            r = await client.get(store.graphql_url, params={"query": query})
            r.raise_for_status()
            body = r.json()
            if body.get("errors"):
                raise RuntimeError(body["errors"][0].get("message"))
            return body["data"]
        except (httpx.HTTPError, ValueError, RuntimeError) as e:
            if attempt == MAX_RETRIES:
                raise
            log.warning("[%s] request failed (%s), retry %d/%d", store.slug, e, attempt, MAX_RETRIES - 1)
            await asyncio.sleep(5 * attempt)
    raise AssertionError("unreachable")


FALLBACK_PAGE_SIZE = 50


def products_query(store: Store, selector: str, page: int, page_size: int = PAGE_SIZE) -> str:
    fields = ITEM_FIELDS + (CUSTOM_ATTRS if store.barcode_attr else "")
    return (
        f"{{ products({selector}, pageSize: {page_size}, currentPage: {page}) "
        f"{{ total_count page_info {{ total_pages }} items {{ {fields} }} }} }}"
    )


def collect(store: Store, items: list[dict[str, Any]], out: dict[str, dict[str, Any]]) -> None:
    for item in items:
        parsed = parse_item(store, item)
        if parsed:
            out[parsed["sku"]] = parsed


async def fetch_page_in_chunks(
    client: httpx.AsyncClient, store: Store, selector: str, label: str, page: int, out: dict[str, dict[str, Any]]
) -> None:
    """A page can fail on one bad product; re-fetch it in small chunks and skip only the bad chunk."""
    per_page = PAGE_SIZE // FALLBACK_PAGE_SIZE
    for sub in range((page - 1) * per_page + 1, page * per_page + 1):
        try:
            data = await gql(client, store, products_query(store, selector, sub, FALLBACK_PAGE_SIZE))
            collect(store, data["products"]["items"], out)
        except Exception as e:
            log.error("[%s → %s] page %d chunk %d skipped: %s", store.slug.upper(), label, page, sub, e)


async def fetch_listing(
    client: httpx.AsyncClient, store: Store, selector: str, label: str, out: dict[str, dict[str, Any]]
) -> int:
    """Page through one listing into `out` (keyed by sku). Returns total_count."""
    page, total_pages, total = 1, 1, 0
    while page <= total_pages:
        try:
            data = (await gql(client, store, products_query(store, selector, page)))["products"]
        except Exception as e:
            log.warning("[%s → %s] page %d failed (%s), retrying in chunks", store.slug.upper(), label, page, e)
            await fetch_page_in_chunks(client, store, selector, label, page, out)
            page += 1
            continue
        total_pages = data["page_info"]["total_pages"] or 0
        total = data["total_count"]
        collect(store, data["items"], out)
        log.info("[%s → %s] page %d/%d — %d items", store.slug.upper(), label, page, total_pages, len(data["items"]))
        page += 1
    return total


async def fetch_store(store: Store) -> list[dict[str, Any]]:
    products: dict[str, dict[str, Any]] = {}
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=120) as client:
        total = await fetch_listing(client, store, 'search: ""', "ALL", products)
        if total >= SEARCH_CAP:
            # Search results are capped, so walk the top-level categories instead.
            data = await gql(client, store, "{ categoryList(filters: {}) { id children { id name product_count } } }")
            for cat in data["categoryList"][0]["children"] or []:
                if cat["product_count"]:
                    await fetch_listing(
                        client, store, f'filter: {{ category_id: {{ eq: "{cat["id"]}" }} }}', cat["name"], products
                    )
    log.info("[%s] fetched %d products", store.slug.upper(), len(products))
    return list(products.values())


# ── run ───────────────────────────────────────────────────────────────────────

# One store writes to the database at a time: the shared Supabase client isn't safe to
# use from several threads at once, and the free-tier database prefers it anyway.
DB_LOCK = asyncio.Lock()


async def run_store(db: Client | None, store: Store, vendor_id: str | None) -> bool:
    label = store.slug.upper()
    run_id = start_run(db, vendor_id) if db and vendor_id else None
    try:
        items = await fetch_store(store)
        if not items:
            raise RuntimeError("no products fetched")
        changes = 0
        if run_id:
            async with DB_LOCK:
                changes = await asyncio.to_thread(save_products, db, label, vendor_id, items)
        if run_id:
            finish_run(db, run_id, products_seen=len(items), price_changes=changes)
        return True
    except Exception as e:
        log.exception("[%s] run failed", label)
        if run_id:
            finish_run(db, run_id, error=str(e))
        return False


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stores", nargs="*", help=f"store slugs (default: all of {', '.join(STORES)})")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    unknown = set(args.stores) - set(STORES)
    if unknown:
        parser.error(f"unknown store(s): {', '.join(sorted(unknown))}")
    selected = [STORES[s] for s in (args.stores or STORES)]

    db: Client | None = None
    vendor_ids: dict[str, str] = {}
    if not args.dry_run:
        db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
        vendor_ids = {v["slug"]: v["id"] for v in db.table("vendors").select("id,slug").execute().data}

    results = await asyncio.gather(*(run_store(db, s, vendor_ids.get(s.slug)) for s in selected))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
