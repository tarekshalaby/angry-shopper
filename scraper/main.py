"""
AngryShopper scraper v4 — concurrent price refresh.

HOW IT WORKS
============
Products are already in the DB (seeded from CSV + BFS discovery).
This scraper's only job is to refresh prices and availability:

  For each vendor (concurrently):
    Load every product for that vendor from the DB
    Fetch grocery-item.json for each slug+sku — up to CONCURRENCY at once
    Record price, stock, discount in price_history

New product discovery runs as a separate pass at the END of each run:
  BFS from a seed page → add any new slugs not already in the DB.
  Disabled by default; enable with DISCOVER_NEW=1.

Usage:
    python scraper/main.py

Environment:
    SUPABASE_URL, SUPABASE_KEY  — required
    WEBSHARE_API_KEY            — optional; enables proxy rotation
    DISCOVER_NEW=1              — optional; append BFS discovery pass
"""

import asyncio
import itertools
import json
import logging
import os
import random
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from typing import Any

import cloudscraper
import requests as _requests
from requests.adapters import HTTPAdapter
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

THREAD_WORKERS = 60  # set on the running loop inside run() — see below

# ── config ────────────────────────────────────────────────────────────────────

SUPABASE_URL     = os.environ["SUPABASE_URL"]
SUPABASE_KEY     = os.environ["SUPABASE_KEY"]
WEBSHARE_API_KEY = os.environ.get("WEBSHARE_API_KEY", "")
DISCOVER_NEW     = os.environ.get("DISCOVER_NEW", "0") == "1"

BASE_URL = "https://www.talabat.com/_next/data/manifests"
HEADERS  = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

CONCURRENCY    = 2     # concurrent requests per vendor (set dynamically after proxy load)
REQUEST_DELAY  = 0.5   # seconds between each request start (inside semaphore)
MAX_RETRIES    = 3     # retries on 403/5xx before giving up
PRICE_BATCH_SZ = 100   # rows per price_history upsert
LOG_EVERY      = 100   # log progress every N products

UNAVAIL_PATH   = "/tmp/angry-shopper/unavailable.json"

# BFS discovery settings (only used when DISCOVER_NEW=1)
SEED_CAT    = "bakery"
SEED_SUBCAT = "toast"
SEED_PAGES  = 5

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
class Product:
    id: str
    slug: str
    sku: str


# ── HTTP (cloudscraper + proxy rotation) ──────────────────────────────────────

_scraper = cloudscraper.create_scraper()

# Expand the connection pool to handle 5 vendors × 8 concurrent = 40 connections.
# Default pool_maxsize=10 causes "pool full" warnings and dropped connections.
_pool_adapter = HTTPAdapter(pool_connections=60, pool_maxsize=60)
_scraper.mount("http://",  _pool_adapter)
_scraper.mount("https://", _pool_adapter)

_proxy_cycle: "itertools.cycle | None" = None


def _get(url: str, params: dict) -> dict:
    """Sync GET with retry + proxy rotation. Raises on persistent failure."""
    last_exc: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        proxies = None
        if _proxy_cycle is not None:
            p = next(_proxy_cycle)
            proxies = {"http": p, "https": p}
        try:
            resp = _scraper.get(url, params=params, headers=HEADERS,
                                proxies=proxies, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_exc = exc
            status = getattr(getattr(exc, "response", None), "status_code", 0)
            if status and status not in (403, 429, 500, 502, 503, 504):
                raise          # 404 = product gone, don't retry
            if attempt < MAX_RETRIES:
                continue
    raise last_exc  # type: ignore[misc]


async def _aget(url: str, params: dict) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, partial(_get, url, params))


async def fetch_detail(branch: Branch, slug: str, sku: str) -> tuple[dict, list]:
    """Returns (item_dict, fbt_list). Raises on error."""
    data = await _aget(f"{BASE_URL}/grocery-item.json", {
        "aid": "8208", "countrySlug": "egypt", "vertical": "grocery",
        "branchId":   branch.talabat_branch_id,
        "branchSlug": branch.branch_slug,
        "itemSlug":   slug,
        "itemSku":    str(sku),
    })
    state = data.get("pageProps", {}).get("initialState", {})
    return state.get("item", {}), state.get("itemsSwimlane", [])


async def fetch_seed_page(branch: Branch, page: int) -> list[dict]:
    data = await _aget(f"{BASE_URL}/grocery-items.json", {
        "aid": "8208", "countrySlug": "egypt", "vertical": "grocery",
        "branchId":        branch.talabat_branch_id,
        "branchSlug":      branch.branch_slug,
        "categorySlug":    SEED_CAT,
        "subCategorySlug": SEED_SUBCAT,
        "page":            str(page),
    })
    return (data.get("pageProps", {})
                .get("initialState", {})
                .get("itemsData", {})
                .get("items", []))


# ── database helpers ──────────────────────────────────────────────────────────

def load_vendors(db: Client) -> list[Vendor]:
    return [Vendor(**{k: r[k] for k in ("id","name","slug")})
            for r in db.table("vendors").select("id,name,slug").execute().data]


def load_branch(db: Client, vendor_id: str) -> Branch | None:
    rows = (db.table("branches").select("*")
              .eq("vendor_id", vendor_id).execute().data)
    return Branch(**rows[0]) if rows else None


def load_products(db: Client, vendor_id: str) -> list[Product]:
    """Load ALL products for a vendor, paginating past the 1000-row limit."""
    all_rows: list[dict] = []
    page_size = 1000
    offset = 0
    while True:
        rows = (
            db.table("products")
            .select("id,slug,sku")
            .eq("vendor_id", vendor_id)
            .range(offset, offset + page_size - 1)
            .execute()
            .data
        )
        all_rows.extend(rows)
        if len(rows) < page_size:
            break
        offset += page_size
    return [Product(id=r["id"], slug=r["slug"], sku=str(r["sku"])) for r in all_rows]


def count_completed_runs(db: Client) -> int:
    """Count how many runs have finished successfully — used for recheck scheduling."""
    result = (
        db.table("scrape_runs")
        .select("id", count="exact")
        .eq("status", "done")
        .execute()
    )
    return result.count or 0


def create_run(db: Client) -> str:
    return db.table("scrape_runs").insert({"status": "running"}).execute().data[0]["id"]


def finish_run(db: Client, run_id: str, status: str = "done") -> None:
    db.table("scrape_runs").update({
        "status": status,
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", run_id).execute()


def flush_prices(db: Client, batch: list[dict]) -> None:
    if not batch:
        return
    db.table("price_history").upsert(
        batch,
        on_conflict="product_id,vendor_id,run_id",
        ignore_duplicates=True,
    ).execute()


def insert_product(db: Client, item: dict, vendor: Vendor,
                   branch: Branch, image_url: str | None) -> str:
    result = db.table("products").insert({
        "sku":           str(item.get("sku", "")),
        "title":         item.get("title", ""),
        "slug":          item.get("slug", ""),
        "description":   item.get("description"),
        "image_url":     image_url,
        "vendor_id":     vendor.id,
        "branch_id":     branch.id,
        "subcategory_id": None,
    }).execute()
    return result.data[0]["id"]


# ── unavailable-skip helpers ──────────────────────────────────────────────────

def load_unavailable() -> dict[str, Any]:
    """
    Load persisted unavailable product IDs from the previous run.
    Returns dict with keys: run_number, vendors (vendor_id → [product_id, ...])
    """
    try:
        with open(UNAVAIL_PATH) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {"run_number": 0, "vendors": {}}


def save_unavailable(run_number: int, vendor_unavail: dict[str, list[str]]) -> None:
    """Persist unavailable product IDs for the next run's skip logic."""
    payload = {"run_number": run_number, "vendors": vendor_unavail}
    tmp = UNAVAIL_PATH + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(payload, f)
        os.replace(tmp, UNAVAIL_PATH)
    except OSError as exc:
        log.warning("Could not save unavailable list: %s", exc)


# ── live status ───────────────────────────────────────────────────────────────

STATUS_PATH = "/var/log/angry-shopper/status.json"
_status: dict[str, Any] = {}
_vendor_progress: dict[str, dict] = {}
_run_started: datetime = datetime.now(timezone.utc)


def _write_status() -> None:
    try:
        elapsed = (datetime.now(timezone.utc) - _run_started).total_seconds()
        total_done  = sum(v["done"]  for v in _vendor_progress.values())
        total_total = sum(v["total"] for v in _vendor_progress.values())
        total_found = sum(v["found"] for v in _vendor_progress.values())
        payload = {
            "run_id":     _status.get("run_id", ""),
            "phase":      "price-refresh",
            "started_at": _run_started.isoformat(),
            "vendors":    _vendor_progress,
            "totals": {
                "done":         total_done,
                "total":        total_total,
                "found":        total_found,
                "elapsed_s":    int(elapsed),
                "pct":          round(total_done / total_total * 100, 1) if total_total else 0,
                "rate_per_min": round(total_done / elapsed * 60, 1) if elapsed > 0 else 0,
            },
            "current_product": _status.get("current_product"),
        }
        tmp = STATUS_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(payload, f, default=str)
        os.replace(tmp, STATUS_PATH)
    except Exception as exc:
        log.debug("_write_status failed: %s", exc)


# ── concurrent price refresh ──────────────────────────────────────────────────

async def refresh_vendor(
    db: Client,
    vendor: Vendor,
    branch: Branch,
    products: list[Product],
    run_id: str,
    total_prices_global: list[int],
) -> None:
    """
    Refresh prices for every product in `products` using CONCURRENCY parallel requests.
    """
    prefix = f"[{vendor.name}]"
    log.info("%s refreshing %d products (concurrency=%d)", prefix, len(products), CONCURRENCY)

    _vendor_progress[vendor.name] = {
        "done": 0, "total": len(products), "found": 0, "unavailable": 0,
    }
    _write_status()

    sem = asyncio.Semaphore(CONCURRENCY)

    # Shared mutable state — safe because asyncio is single-threaded and we
    # never await between reads and writes of these variables.
    price_batch: list[dict] = []
    found       = 0
    unavailable = 0
    done_count  = 0

    async def process_one(product: Product) -> None:
        nonlocal found, unavailable, done_count

        async with sem:
            await asyncio.sleep(REQUEST_DELAY)

            try:
                detail, _ = await fetch_detail(branch, product.slug, product.sku)
            except Exception as exc:
                status_code = getattr(getattr(exc, "response", None), "status_code", 0)
                if status_code != 404:
                    log.debug("%s error %s: %s", prefix, product.slug, exc)
                unavailable += 1
                done_count  += 1
                _vendor_progress[vendor.name]["done"]        = done_count
                _vendor_progress[vendor.name]["unavailable"] = unavailable
                _write_status()
                return

            price = detail.get("price") if detail else None
            if price is None:
                unavailable += 1
                done_count  += 1
                _vendor_progress[vendor.name]["done"]        = done_count
                _vendor_progress[vendor.name]["unavailable"] = unavailable
                _write_status()
                return

            # Product is available — record price
            found      += 1
            done_count += 1

            price_batch.append({
                "product_id":     product.id,
                "vendor_id":      vendor.id,
                "price":          price,
                "original_price": detail.get("originalPrice"),
                "discount":       detail.get("discount"),
                "discount_pct":   detail.get("discountPercentage"),
                "stock_amount":   detail.get("stockAmount"),
                "run_id":         run_id,
            })

            _status["current_product"] = {
                "title":     detail.get("title", ""),
                "image_url": detail.get("image"),
            }
            _vendor_progress[vendor.name]["done"]  = done_count
            _vendor_progress[vendor.name]["found"] = found
            _write_status()

            # Flush in batches (sync call — blocks event loop briefly, that's fine)
            if len(price_batch) >= PRICE_BATCH_SZ:
                flush_prices(db, price_batch)
                total_prices_global[0] += len(price_batch)
                price_batch.clear()

    # Launch all tasks; log progress as they complete
    tasks = [asyncio.create_task(process_one(p)) for p in products]
    completed = 0
    for coro in asyncio.as_completed(tasks):
        await coro
        completed += 1
        if completed % LOG_EVERY == 0:
            pct = completed / len(products) * 100
            log.info("%s  %d/%d (%.0f%%)  found=%d  unavail=%d",
                     prefix, completed, len(products), pct, found, unavailable)

    # Final flush
    flush_prices(db, price_batch)
    total_prices_global[0] += len(price_batch)

    log.info("%s done — %d/%d with prices, %d unavailable",
             prefix, found, len(products), unavailable)


# ── BFS discovery (optional) ──────────────────────────────────────────────────

async def discover_new_products(
    db: Client,
    vendor: Vendor,
    branch: Branch,
    run_id: str,
) -> int:
    """BFS via FBT to find products not yet in the DB. Returns count added."""
    prefix = f"[{vendor.name} — discovery]"
    log.info("%s starting", prefix)

    existing = {
        r["slug"]
        for r in db.table("products").select("slug").eq("vendor_id", vendor.id).execute().data
    }

    visited: set[str] = set()
    queue: deque[dict] = deque()
    added = 0

    for page in range(1, SEED_PAGES + 1):
        try:
            await asyncio.sleep(REQUEST_DELAY)
            items = await fetch_seed_page(branch, page)
            for item in items:
                sku = str(item.get("sku", ""))
                if sku and sku not in visited:
                    queue.append(item)
        except Exception as exc:
            log.warning("%s seed page %d failed: %s", prefix, page, exc)
            break

    while queue:
        item_data = queue.popleft()
        sku  = str(item_data.get("sku", ""))
        slug = item_data.get("slug", "")
        if not sku or not slug or sku in visited:
            continue
        visited.add(sku)

        if slug in existing:
            continue

        await asyncio.sleep(REQUEST_DELAY)
        try:
            detail, fbt_items = await fetch_detail(branch, slug, sku)
        except Exception:
            detail, fbt_items = {}, []

        if detail and detail.get("price") is not None:
            image_url = detail.get("image")
            try:
                product_id = insert_product(db, detail, vendor, branch, image_url)
                existing.add(slug)
                added += 1
                db.table("price_history").insert({
                    "product_id":     product_id,
                    "vendor_id":      vendor.id,
                    "price":          detail["price"],
                    "original_price": detail.get("originalPrice"),
                    "discount":       detail.get("discount"),
                    "discount_pct":   detail.get("discountPercentage"),
                    "stock_amount":   detail.get("stockAmount"),
                    "run_id":         run_id,
                }).execute()
                log.info("%s + %s (sku=%s)", prefix, detail.get("title",""), sku)
            except Exception as exc:
                log.error("%s insert failed: %s", prefix, exc)

        for fbt in fbt_items:
            fbt_sku = str(fbt.get("sku", ""))
            if fbt_sku and fbt_sku not in visited:
                queue.append(fbt)

    log.info("%s done — %d new products added", prefix, added)
    return added


# ── orchestration ─────────────────────────────────────────────────────────────

async def run(db: Client) -> None:
    global _run_started, _proxy_cycle

    # asyncio.run() creates a fresh event loop — set executor HERE, not at module level
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=THREAD_WORKERS))

    _run_started = datetime.now(timezone.utc)
    run_id = create_run(db)
    _status["run_id"] = run_id
    log.info("Run %s started", run_id)

    try:
        # Load proxies
        if WEBSHARE_API_KEY:
            try:
                r = _requests.get(
                    "https://proxy.webshare.io/api/v2/proxy/list/",
                    params={"mode": "direct", "page_size": 100},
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
                # Scale concurrency to proxy count: at most 1 concurrent request
                # per proxy per vendor, so no single proxy IP gets hammered.
                global CONCURRENCY
                n_vendors = 5
                CONCURRENCY = max(1, len(urls) // n_vendors)
                log.info("Concurrency set to %d per vendor (%d total)",
                         CONCURRENCY, CONCURRENCY * n_vendors)
            except Exception as exc:
                log.warning("Could not load proxies: %s — running direct", exc)

        vendors   = load_vendors(db)
        run_count = count_completed_runs(db)
        log.info("Loaded %d vendors — completed runs so far: %d", len(vendors), run_count)

        total_prices  = [0]

        # ── Phase 1: price refresh ────────────────────────────────────────────
        log.info("Phase 1: price refresh across all vendors (concurrent)")

        async def vendor_task(vendor: Vendor) -> None:
            branch = load_branch(db, vendor.id)
            if not branch:
                log.warning("%s — no branch, skipping", vendor.name)
                return

            all_products = load_products(db, vendor.id)
            log.info("%s — %d products to refresh", vendor.name, len(all_products))

            _vendor_progress[vendor.name] = {
                "done":        0,
                "total":       len(all_products),
                "found":       0,
                "unavailable": 0,
            }

            await refresh_vendor(db, vendor, branch, all_products, run_id, total_prices)

        await asyncio.gather(*(vendor_task(v) for v in vendors))

        # ── Phase 2: discover new products (optional) ─────────────────────────
        if DISCOVER_NEW:
            log.info("Phase 2: BFS discovery for new products")
            primary = vendors[0]
            branch  = load_branch(db, primary.id)
            if branch:
                await discover_new_products(db, primary, branch, run_id)

        elapsed = (datetime.now(timezone.utc) - _run_started).total_seconds()
        finish_run(db, run_id, "done")
        log.info("Run %s done — %d prices in %.0fs (%.1f/min)",
                 run_id, total_prices[0], elapsed, total_prices[0] / elapsed * 60)

    except Exception as exc:
        finish_run(db, run_id, "error")
        log.error("Run %s failed: %s", run_id, exc)
        raise


# ── entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    db = create_client(SUPABASE_URL, SUPABASE_KEY)
    asyncio.run(run(db))


if __name__ == "__main__":
    main()
