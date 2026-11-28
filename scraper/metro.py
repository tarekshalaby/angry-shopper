"""
Metro Egypt direct website scraper — synchronous.

Scrapes metro-markets.com (SSR Magento, no JS needed).
Products go into the same `products` + `price_history` tables.

  vendor_id  = Metro's vendor UUID
  branch_id  = "Metro Thawra Website" branch
  sku        = "metro-{product_id}"  (e.g. "metro-21437")

Usage:
    python scraper/metro.py

Environment:
    SUPABASE_URL, SUPABASE_KEY  — required
    WEBSHARE_API_KEY            — optional; enables proxy rotation
"""

import itertools
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from dotenv import load_dotenv
from supabase import create_client, Client
import requests
from requests.adapters import HTTPAdapter

load_dotenv()

# ── logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("metro")

# ── config ────────────────────────────────────────────────────────────────────

SUPABASE_URL     = os.environ["SUPABASE_URL"]
SUPABASE_KEY     = os.environ["SUPABASE_KEY"]
WEBSHARE_API_KEY = os.environ.get("WEBSHARE_API_KEY", "")

BASE_URL          = "https://www.metro-markets.com"
REQUEST_DELAY     = 1.0   # seconds between page fetches
PRICE_BATCH_SZ    = 50
METRO_STATUS_PATH = "/var/log/angry-shopper/metro_status.json"

# Human-readable names for every category ID
CAT_NAMES: dict[int, str] = {
    6: "Dairy",            9: "Bakery",          20: "Confectionary",
    22: "Beverage",        25: "Paper Products",  39: "Metro Brand",
    41: "Yameesh",         1: "Fruit",             3: "Vegetables",
    4: "Home Base",        5: "Deli",              8: "Fresh Juices",
    10: "Frozen Food",    12: "Poultry",           13: "Sea Food",
    14: "Canned Food",    15: "Commodities",       16: "Home Bake",
    17: "Pets",           18: "Milk",              19: "Snacks",
    21: "Hot Drinks",     26: "Home & Fabric Care", 27: "Tobacco",
    28: "Health & Beauty", 32: "Communications",
}

HEADERS = {
    "User-Agent":      "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept":          "text/html,application/xhtml+xml,*/*;q=0.8",
}

# Full Metro category list (slug, id).
# IDs not in the main nav are fetched via /categoryl1/x/{id} — the server resolves by ID.
CATEGORIES: list[tuple[str, int]] = [
    # Nav categories
    ("Dairy",           6),
    ("Bakery",          9),
    ("Confectionary",  20),
    ("Beverage",       22),
    ("Paper-Products", 25),
    ("Metro",          39),
    ("Yameesh",        41),
    # Hidden categories (discovered by probing IDs 1-60)
    ("x",  1),   # Fruit
    ("x",  3),   # Vegetables
    ("x",  4),   # Home-Base
    ("x",  5),   # Deli
    ("x",  8),   # Fresh-Juices
    ("x", 10),   # Frozen-Food
    ("x", 12),   # Poultry
    ("x", 13),   # Sea-Food
    ("x", 14),   # Canned-Food
    ("x", 15),   # Commodities
    ("x", 16),   # Home-Bake
    ("x", 17),   # Pets
    ("x", 18),   # Milk
    ("x", 19),   # Snacks
    ("x", 21),   # Hot-Drinks
    ("x", 26),   # Home-and-Fabric-Care
    ("x", 27),   # Tobacco
    ("x", 28),   # Health-and-Beauty
    ("x", 32),   # Communications
]

# ── status writer ────────────────────────────────────────────────────────────

def _write_metro_status(status: dict) -> None:
    try:
        with open(METRO_STATUS_PATH, "w") as f:
            json.dump(status, f)
    except Exception:
        pass


# ── HTTP ──────────────────────────────────────────────────────────────────────

_proxy_cycle: "itertools.cycle | None" = None
_session = requests.Session()
_session.headers.update(HEADERS)
_adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20)
_session.mount("http://",  _adapter)
_session.mount("https://", _adapter)


def get(url: str, params: dict | None = None, timeout: int = 20) -> requests.Response:
    """GET with proxy rotation and 3-attempt retry."""
    proxies = None
    if _proxy_cycle is not None:
        p = next(_proxy_cycle)
        proxies = {"http": p, "https": p}

    for attempt in range(3):
        try:
            r = _session.get(url, params=params, proxies=proxies, timeout=timeout)
            r.raise_for_status()
            return r
        except Exception as exc:
            if attempt == 2:
                raise
            wait = 2 ** attempt
            log.debug("Retry %d for %s (%s) — waiting %ds", attempt + 1, url, exc, wait)
            time.sleep(wait)
            if _proxy_cycle is not None:
                p = next(_proxy_cycle)
                proxies = {"http": p, "https": p}
    raise RuntimeError("unreachable")


# ── parsers ───────────────────────────────────────────────────────────────────

def parse_category_page(html: str) -> tuple[list[dict], int]:
    """
    Returns (products, last_page).
    Each product: external_id, name, price, original_price, discount_pct, image_url, slug
    """
    pages     = re.findall(r"[?&]page=(\d+)", html)
    last_page = max((int(p) for p in pages), default=1)

    cards = re.findall(
        r'class="product-card card"\s+data-id="(\d+)"[^>]*>(.*?)(?=class="product-card card"|<footer|</main)',
        html, re.DOTALL,
    )

    products: list[dict] = []
    for ext_id, card_html in cards:
        url_m   = re.search(r'href="(https://www\.metro-markets\.com/product/([^"]+))"', card_html)
        name_m  = re.search(r"<h5>(.*?)</h5>", card_html, re.DOTALL)
        after_m = re.search(r'class="after"[^>]*>\s*([\d.]+)', card_html)
        before_m = re.search(r'class="before"[^>]*>\s*([\d.]+)', card_html)
        img_m   = re.search(r'data-src="(https://metro-website-images\.s3[^"]+)"', card_html) \
               or re.search(r'background-image:\s*url\([\'"]?(https://metro-website-images[^\'")]+)', card_html)
        disc_m  = re.search(r"([\d.]+)%", card_html)

        if not (url_m and name_m and after_m):
            continue

        price          = float(after_m.group(1))
        original_price = float(before_m.group(1)) if before_m else price

        products.append({
            "external_id":    ext_id,
            "name":           re.sub(r"\s+", " ", name_m.group(1)).strip(),
            "price":          price,
            "original_price": original_price,
            "discount_pct":   float(disc_m.group(1)) if disc_m else 0.0,
            "image_url":      img_m.group(1) if img_m else None,
            "slug":           url_m.group(2),
        })

    return products, last_page


# ── DB helpers ────────────────────────────────────────────────────────────────

def load_sku_id_map(db: Client, vendor_id: str) -> dict[str, str]:
    """Return {sku: product_id} for all existing Metro-direct products."""
    result: dict[str, str] = {}
    offset = 0
    while True:
        rows = (
            db.table("products")
            .select("id,sku")
            .eq("vendor_id", vendor_id)
            .like("sku", "metro-%")
            .offset(offset)
            .limit(1000)
            .execute()
            .data
        )
        for r in rows:
            result[r["sku"]] = r["id"]
        if len(rows) < 1000:
            break
        offset += 1000
    return result


def insert_product(db: Client, vendor_id: str, branch_id: str, item: dict) -> str | None:
    sku = f"metro-{item['external_id']}"
    try:
        r = db.table("products").insert({
            "sku":         sku,
            "title":       item["name"],
            "slug":        item["slug"],
            "description": item["name"],
            "image_url":   item.get("image_url"),
            "vendor_id":   vendor_id,
            "branch_id":   branch_id,
            "source":      "metro-direct",
            "external_id": str(item["external_id"]),
        }).execute()
        return r.data[0]["id"]
    except Exception as exc:
        log.warning("Insert failed for %s: %s", sku, exc)
        return None


def flush_prices(db: Client, batch: list[dict]) -> None:
    if not batch:
        return
    try:
        db.table("price_history").insert(batch).execute()
    except Exception as exc:
        log.warning("Price flush error: %s", exc)


# ── scraper core ──────────────────────────────────────────────────────────────

def scrape_category(
    db: Client,
    vendor_id: str,
    branch_id: str,
    cat_slug: str,
    cat_id: int,
    sku_id_map: dict[str, str],
    run_id: str,
    totals: dict,
    metro_status: dict,
) -> None:
    cat_name = CAT_NAMES.get(cat_id, f"Cat {cat_id}")
    prefix   = f"[{cat_name}]"

    # Mark category as in-progress in status
    metro_status["current_category"] = cat_name
    metro_status["categories"].setdefault(cat_name, {
        "pages_done": 0, "pages_total": None,
        "products_found": 0, "new_products": 0, "done": False,
    })
    _write_metro_status(metro_status)

    # Page 1 — discover total pages
    try:
        time.sleep(REQUEST_DELAY)
        r = get(f"{BASE_URL}/categoryl1/{cat_slug}/{cat_id}")
        items_p1, last_page = parse_category_page(r.text)
    except Exception as exc:
        log.warning("%s page 1 failed: %s — skipping", prefix, exc)
        metro_status["categories"][cat_name]["done"] = True
        _write_metro_status(metro_status)
        return

    log.info("%s %d pages (~%d products)", prefix, last_page, last_page * 12)

    # Update pages_total now that we know it
    metro_status["categories"][cat_name]["pages_total"] = last_page
    # Recalculate overall pages_total
    metro_status["totals"]["pages_total"] = sum(
        c.get("pages_total") or 0
        for c in metro_status["categories"].values()
    )

    price_batch: list[dict] = []
    new_products = 0
    prices_added = 0

    def process_items(items: list[dict]) -> None:
        nonlocal new_products, prices_added
        for item in items:
            sku = f"metro-{item['external_id']}"
            if sku not in sku_id_map:
                pid = insert_product(db, vendor_id, branch_id, item)
                if not pid:
                    continue
                sku_id_map[sku] = pid
                totals["new"] += 1
                new_products  += 1
            else:
                pid = sku_id_map[sku]

            price_batch.append({
                "product_id":     pid,
                "vendor_id":      vendor_id,
                "price":          item["price"],
                "original_price": item["original_price"],
                "discount":       item["original_price"] - item["price"],
                "discount_pct":   item["discount_pct"],
                "stock_amount":   None,
                "run_id":         run_id,
            })
            prices_added  += 1
            totals["prices"] += 1

            if len(price_batch) >= PRICE_BATCH_SZ:
                flush_prices(db, price_batch)
                price_batch.clear()

    def _update_status_after_page(page_num: int) -> None:
        c = metro_status["categories"][cat_name]
        c["pages_done"]     = page_num
        c["products_found"] = prices_added
        c["new_products"]   = new_products
        t = metro_status["totals"]
        t["products_found"] = totals["prices"]
        t["new_products"]   = totals["new"]
        t["pages_done"]     = sum(v.get("pages_done", 0) for v in metro_status["categories"].values())
        t["elapsed_s"]      = int(time.time() - metro_status["_start"])
        pages_total         = t.get("pages_total") or 1
        t["pct"]            = round(t["pages_done"] / pages_total * 100, 1) if pages_total else 0
        _write_metro_status(metro_status)

    process_items(items_p1)
    _update_status_after_page(1)

    for page in range(2, last_page + 1):
        time.sleep(REQUEST_DELAY)
        try:
            r = get(f"{BASE_URL}/categoryl1/{cat_slug}/{cat_id}", params={"page": page})
            items, _ = parse_category_page(r.text)
            process_items(items)
            log.info("%s page %d/%d — %d prices so far", prefix, page, last_page, prices_added)
            _update_status_after_page(page)
        except Exception as exc:
            log.warning("%s page %d failed: %s", prefix, page, exc)

    flush_prices(db, price_batch)

    # Mark done
    metro_status["categories"][cat_name]["done"] = True
    metro_status["categories_done"] = sum(
        1 for c in metro_status["categories"].values() if c.get("done")
    )
    _update_status_after_page(last_page)

    log.info("%s done — %d prices, %d new products", prefix, prices_added, new_products)


def run() -> None:
    global _proxy_cycle

    db = create_client(SUPABASE_URL, SUPABASE_KEY)

    # Load proxies
    if WEBSHARE_API_KEY:
        try:
            r = requests.get(
                "https://proxy.webshare.io/api/v2/proxy/list/",
                params={"mode": "direct", "page_size": 250},
                headers={"Authorization": f"Token {WEBSHARE_API_KEY}"},
                timeout=15,
            )
            r.raise_for_status()
            urls = [
                f"http://{p['username']}:{p['password']}@{p['proxy_address']}:{p['port']}"
                for p in r.json()["results"]
            ]
            random.shuffle(urls)
            _proxy_cycle = itertools.cycle(urls)
            log.info("Loaded %d proxies", len(urls))
        except Exception as exc:
            log.warning("Could not load proxies: %s — running direct", exc)

    # Load vendor + branch
    vendor = db.table("vendors").select("id,name").eq("slug", "metro").single().execute().data
    branch = (
        db.table("branches")
        .select("id")
        .eq("vendor_id", vendor["id"])
        .eq("branch_slug", "metro-thawra-website")
        .single()
        .execute()
        .data
    )
    log.info("Vendor: %s | Branch: metro-thawra-website", vendor["name"])

    run_id = db.table("scrape_runs").insert({"status": "running"}).execute().data[0]["id"]
    log.info("Run ID: %s", run_id)

    sku_id_map = load_sku_id_map(db, vendor["id"])
    log.info("Loaded %d existing Metro-direct products", len(sku_id_map))

    totals = {"new": 0, "prices": 0}
    start  = time.time()

    metro_status: dict = {
        "run_id":           run_id,
        "started_at":       datetime.now(timezone.utc).isoformat(),
        "phase":            "metro",
        "current_category": None,
        "categories_done":  0,
        "categories_total": len(CATEGORIES),
        "categories":       {},
        "totals": {
            "pages_done":     0,
            "pages_total":    None,
            "products_found": 0,
            "new_products":   0,
            "elapsed_s":      0,
            "pct":            0,
        },
        "_start": start,   # internal — not shown in UI but used for elapsed calc
    }
    _write_metro_status(metro_status)

    for cat_slug, cat_id in CATEGORIES:
        scrape_category(
            db, vendor["id"], branch["id"],
            cat_slug, cat_id,
            sku_id_map, run_id, totals,
            metro_status,
        )

    elapsed = time.time() - start

    # Final status
    metro_status["phase"]           = "done"
    metro_status["current_category"] = None
    metro_status["totals"]["elapsed_s"] = int(elapsed)
    metro_status["totals"]["pct"]       = 100
    _write_metro_status(metro_status)

    db.table("scrape_runs").update({"status": "done"}).eq("id", run_id).execute()
    log.info(
        "Metro scrape complete in %.0fs — %d new products, %d prices",
        elapsed, totals["new"], totals["prices"],
    )


if __name__ == "__main__":
    run()
