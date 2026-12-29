"""
Magento GraphQL scraper for Gourmet, Hyper One, Seoudi and Spinneys.

Every run upserts the current state of each product into `products` and writes a
`price_history` row only when a product is new or its price changed.

All four stock per branch: their catalogue without a branch lists nearly everything as in
stock. With a branch's inventory source — a `sourcecode` header, or for Gourmet the
`context_ge_msi_source_code` cookie its site sets — they answer for that branch: Seoudi and
Gourmet flag each product IN_STOCK/OUT_OF_STOCK, Spinneys and Hyper One leave out what the
branch doesn't have. Prices are the same at every branch. So after the
full catalogue we ask each branch that serves one of our neighbourhoods (the `branches` table,
filled by branches.py) and record products.branch_mask: bit i = in stock at the branch with
bit i. A product counts as in stock when at least one of those branches has it.

Usage:
    python scraper/magento.py                 # all Magento stores
    python scraper/magento.py gourmet seoudi  # selected stores
    python scraper/magento.py --dry-run       # fetch only, no DB writes
"""

import argparse
import asyncio
import json
import logging
import math
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import httpx
from dotenv import load_dotenv
from supabase import Client, create_client

import robots
from bot import USER_AGENT
from gaps import Gaps
from store_db import finish_run, listed_skus, save_products, start_run

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

REQUEST_DELAY = 1.5
PAGE_SIZE = 500
EVERYTHING = 'search: ""'
ORDER = "sort: { name: ASC }"  # without one, Seoudi shuffles its products between pages
COMPLETE = 0.99              # of the products a search says it has: a few come and go while we read
SPLIT_ABOVE = 9_000          # products: see searches()
TOP_PRICE = 10_000_000
MAX_RETRIES = 4


@dataclass(frozen=True)
class Store:
    slug: str
    graphql_url: str
    product_url: str              # format string with {url_key} and {url_suffix}
    barcode_attr: str | None = None
    # How a branch listing shows stock: "flag" = every product with its stock_status (Seoudi,
    # Gourmet), "listed" = only what the branch has (Spinneys, Hyper One). None = no branches.
    branch_stock: str | None = None
    branch_cookie: str | None = None  # the branch goes in this cookie instead of a sourcecode header


STORES: dict[str, Store] = {
    s.slug: s
    for s in [
        Store("gourmet",  "https://gourmetegypt.com/graphql",
              "https://gourmetegypt.com/{url_key}", branch_stock="flag",
              branch_cookie="context_ge_msi_source_code"),
        Store("hyperone", "https://mcprod.hyperone.com.eg/graphql",
              "https://www.hyperone.com.eg/en/{url_key}{url_suffix}", branch_stock="listed"),
        Store("seoudi",   "https://mcprod.seoudisupermarket.com/graphql",
              "https://seoudisupermarket.com/en/{url_key}{url_suffix}", branch_stock="flag"),
        Store("spinneys", "https://mcprod.spinneys-egypt.com/graphql",
              "https://spinneys-egypt.com/en/product/{url_key}",
              barcode_attr="alternative_skus", branch_stock="listed"),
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
        "title": item["name"].strip(" -"),        # Spinneys: "- LYCHEE DRINK - 320ML"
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

async def gql(client: httpx.AsyncClient, store: Store, query: str,
              headers: dict[str, str] | None = None) -> dict[str, Any]:
    for attempt in range(1, MAX_RETRIES + 1):
        await asyncio.sleep(REQUEST_DELAY)
        try:
            # POST, not GET: the stores' CDNs cache GET answers by URL and ignore the branch
            # header, so a cached answer could belong to any branch (or to none).
            r = await client.post(store.graphql_url, json={"query": query}, headers=headers)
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


# What to ask a branch for (see Store.branch_stock). Spinneys takes 8 s a page with stock_status, 1 s without.
STOCK_FIELDS = {"flag": "sku stock_status", "listed": "sku"}


def products_query(store: Store, selector: str, page: int, page_size: int = PAGE_SIZE,
                   fields: str | None = None) -> str:
    fields = fields or ITEM_FIELDS + (CUSTOM_ATTRS if store.barcode_attr else "")
    return (
        f"{{ products({selector}, {ORDER}, pageSize: {page_size}, currentPage: {page}) "
        f"{{ total_count page_info {{ total_pages }} items {{ {fields} }} }} }}"
    )


def collect(store: Store, items: list[dict[str, Any]], out: dict[str, dict[str, Any]]) -> None:
    for item in items:
        parsed = parse_item(store, item)
        if parsed:
            out[parsed["sku"]] = parsed


Sink = Callable[[list[dict[str, Any]]], None]


@dataclass
class Listing:
    """What to ask for and where the items go: the full catalogue, or one branch's stock."""
    sink: Sink
    fields: str | None = None                 # None = full product fields
    headers: dict[str, str] | None = None     # one branch: see branch_headers
    gaps: Gaps = field(default_factory=Gaps)
    seen: set[str] = field(default_factory=set)   # by the search we're reading now

    def take(self, items: list[dict[str, Any]]) -> None:
        self.seen.update(item["sku"] for item in items)
        self.sink(items)


def costing(low: float, high: float) -> str:
    """Selects the products with a price from low to high, both included."""
    return f'{EVERYTHING}, filter: {{ price: {{ from: "{low:.2f}", to: "{high:.2f}" }} }}'


async def searches(client: httpx.AsyncClient, store: Store) -> list[str]:
    """
    Searches that together list the whole shop. A search shows at most 10,000 products, and its total
    then reads just under that (Spinneys: 9,995 of 28,900). So a shop that may be bigger is read in
    price ranges small enough to be shown whole. A product priced right between two is in both.
    """
    async def total(selector: str) -> int:
        data = await gql(client, store, f"{{ products({selector}, pageSize: 1) {{ total_count }} }}")
        return data["products"]["total_count"]

    if await total(EVERYTHING) < SPLIT_ABOVE:
        return [EVERYTHING]
    found: list[str] = []
    ranges = [(0.0, float(TOP_PRICE))]
    while ranges:
        low, high = ranges.pop()
        middle = round(math.sqrt(max(low, 1) * high), 2)      # not halfway: most prices are low
        if low < middle < high and await total(costing(low, high)) >= SPLIT_ABOVE:
            ranges += [(middle, high), (low, middle)]
        else:
            found.append(costing(low, high))
    return found


async def fetch_page_in_chunks(
    client: httpx.AsyncClient, store: Store, selector: str, label: str, page: int, listing: Listing
) -> None:
    """A page can fail on one bad product; re-fetch it in small chunks and skip only the bad chunk."""
    per_page = PAGE_SIZE // FALLBACK_PAGE_SIZE
    for sub in range((page - 1) * per_page + 1, page * per_page + 1):
        try:
            q = products_query(store, selector, sub, FALLBACK_PAGE_SIZE, listing.fields)
            listing.take((await gql(client, store, q, listing.headers))["products"]["items"])
        except Exception as e:
            listing.gaps.missed(f"{store.slug.upper()} → {label}, page {page}, chunk {sub}", e)
        else:
            listing.gaps.read()


async def fetch_listing(
    client: httpx.AsyncClient, store: Store, selector: str, label: str, listing: Listing
) -> None:
    """Page through one search into listing.sink. If the shop changed its order meanwhile, look once more."""
    gaps_before = len(listing.gaps)
    listing.seen.clear()
    for look in ("", ", second look"):
        page, total_pages, total = 1, 1, 0
        while page <= total_pages:
            try:
                q = products_query(store, selector, page, fields=listing.fields)
                data = (await gql(client, store, q, listing.headers))["products"]
            except Exception as e:
                log.warning("[%s → %s] page %d failed (%s), retrying in chunks", store.slug.upper(), label, page, e)
                await fetch_page_in_chunks(client, store, selector, label, page, listing)
                page += 1
                continue
            total_pages, total = data["page_info"]["total_pages"] or 0, data["total_count"]
            listing.take(data["items"])
            log.info("[%s → %s] page %d/%d — %d items", store.slug.upper(), label, page, total_pages, len(data["items"]))
            page += 1
        if len(listing.gaps) > gaps_before or len(listing.seen) >= COMPLETE * total:
            return
        short = f"{store.slug.upper()} → {label}{look}, {len(listing.seen)} different products of {total}"
        log.warning("[%s]", short)
    listing.gaps.append(short)


async def fetch_everything(client: httpx.AsyncClient, store: Store, selectors: list[str], label: str,
                           listing: Listing) -> None:
    for n, selector in enumerate(selectors, 1):
        part = f"{label} {n}/{len(selectors)}" if len(selectors) > 1 else label
        await fetch_listing(client, store, selector, part, listing)


def by_number(skus: list[str]) -> list[str]:
    """Searches for these very products."""
    return [f"filter: {{ sku: {{ in: {json.dumps(skus[start:start + PAGE_SIZE])} }} }}"
            for start in range(0, len(skus), PAGE_SIZE)]


async def fetch_store(store: Store, branches: list[dict[str, Any]],
                      listed: Iterable[str] = ()) -> tuple[list[dict[str, Any]], Gaps]:
    """
    Everything the store sells. A product can slip between two pages, or be missing from the shop's
    own search (2 of Seoudi's), so we ask by number for those we list (`listed`) or a branch has but
    we didn't come across. Only what the shop doesn't have by number either is gone.
    """
    products: dict[str, dict[str, Any]] = {}
    catalogue = Listing(lambda items: collect(store, items, products))

    async def ask_for(skus: Iterable[str]) -> list[str]:
        missing = [sku for sku in skus if sku not in products]
        await fetch_everything(client, store, by_number(missing), f"{len(missing)} by number", catalogue)
        return by_number([sku for sku in missing if sku in products])

    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=120) as client:
        await robots.check(client, store.graphql_url, pace=REQUEST_DELAY)
        selectors = await searches(client, store)
        await fetch_everything(client, store, selectors, "ALL", catalogue)
        selectors += await ask_for(listed)
        if store.branch_stock and branches:
            stock = await fetch_branch_stock(client, store, selectors, branches)
            await ask_for(stock)
            for sku, p in products.items():
                p["branch_mask"] = stock.get(sku, 0)
                p["in_stock"] = p["branch_mask"] != 0
            log.info("[%s] %d of %d products in stock at one of %d branches", store.slug.upper(),
                     sum(p["in_stock"] for p in products.values()), len(products), len(branches))
    log.info("[%s] fetched %d products", store.slug.upper(), len(products))
    return list(products.values()), catalogue.gaps


def branch_headers(store: Store, code: str) -> dict[str, str]:
    # A Cookie header set on the request wins over the client's cookie jar.
    return {"Cookie": f"{store.branch_cookie}={code}"} if store.branch_cookie else {"sourcecode": code}


async def fetch_branch_stock(client: httpx.AsyncClient, store: Store, selectors: list[str],
                             branches: list[dict[str, Any]]) -> dict[str, int]:
    """
    The branch_mask of every product at least one branch has. The selectors must be the catalogue's:
    Spinneys cuts a search off at 10,000 products before it leaves out what the branch doesn't have,
    so a branch's total says nothing (Mall of Arabia: 6,266, but 17,904 in price ranges).
    """
    masks: dict[str, int] = {}
    for b in branches:
        stocked: set[str] = set()
        listing = Listing(lambda items: stocked.update(i["sku"] for i in items
                                                       if i.get("stock_status", "IN_STOCK") == "IN_STOCK"),
                          fields=STOCK_FIELDS[store.branch_stock], headers=branch_headers(store, b["code"]))
        try:
            await fetch_everything(client, store, selectors, f'branch {b["name"]}', listing)
        except Exception as e:
            # Without this branch's answer we can't say what it stocks; better to keep the
            # last known state than to mark everything there out of stock.
            raise RuntimeError(f'branch {b["code"]} ({b["name"]}) failed: {e}') from e
        for sku in stocked:
            masks[sku] = masks.get(sku, 0) | 1 << b["bit"]
        log.info("[%s] branch %s: %d products in stock", store.slug.upper(), b["name"], len(stocked))
    return masks


# ── run ───────────────────────────────────────────────────────────────────────

# One store writes to the database at a time: the shared Supabase client isn't safe to
# use from several threads at once, and the free-tier database prefers it anyway.
DB_LOCK = asyncio.Lock()


def load_branches(db: Client | None, vendor_id: str | None) -> list[dict[str, Any]]:
    if not (db and vendor_id):
        return []
    return (db.table("branches").select("code,name,bit").eq("vendor_id", vendor_id)
            .eq("active", True).order("bit").execute().data)


async def run_store(db: Client | None, store: Store, vendor_id: str | None,
                    branches: list[dict[str, Any]], listed: list[str]) -> bool:
    label = store.slug.upper()
    run_id = start_run(db, vendor_id) if db and vendor_id else None
    try:
        items, gaps = await fetch_store(store, branches, listed)
        if not items:
            raise RuntimeError("no products fetched")
        changes = 0
        if run_id:
            async with DB_LOCK:
                changes = await asyncio.to_thread(save_products, db, label, vendor_id, items, gaps)
        if run_id:
            finish_run(db, run_id, products_seen=len(items), price_changes=changes)
        return True
    except Exception as e:
        log.exception("[%s] run failed", label)
        if run_id:
            finish_run(db, run_id, error=str(e) or repr(e))
        return False


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stores", nargs="*", help=f"store slugs (default: all of {', '.join(STORES)})")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-branches", action="store_true", help="skip the per-branch stock pass")
    args = parser.parse_args()
    unknown = set(args.stores) - set(STORES)
    if unknown:
        parser.error(f"unknown store(s): {', '.join(sorted(unknown))}")
    selected = [STORES[s] for s in (args.stores or STORES)]

    # The database is read even on a dry run, for each store's branches and the products we list.
    reader = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    vendor_ids = {v["slug"]: v["id"] for v in reader.table("vendors").select("id,slug").execute().data}
    branches = {s.slug: load_branches(reader, vendor_ids.get(s.slug)) if s.branch_stock else [] for s in selected}
    listed = {slug: listed_skus(reader, vendor_ids[slug]) if slug in vendor_ids else [] for slug in branches}
    if args.no_branches:
        branches = {k: [] for k in branches}
    db: Client | None = None if args.dry_run else reader

    results = await asyncio.gather(*(run_store(db, s, vendor_ids.get(s.slug), branches[s.slug], listed[s.slug])
                                     for s in selected))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
