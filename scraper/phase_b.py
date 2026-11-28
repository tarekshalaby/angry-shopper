"""
Phase B standalone — price-check every known Talabat Mart slug
against all other vendor branches concurrently.

Run: python scraper/phase_b.py
"""

import asyncio
import itertools
import json
import logging
import os
import random
from datetime import datetime, timezone
from functools import partial
from typing import Any

import cloudscraper
import requests as _requests
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

SUPABASE_URL     = os.environ["SUPABASE_URL"]
SUPABASE_KEY     = os.environ["SUPABASE_KEY"]
WEBSHARE_API_KEY = os.environ.get("WEBSHARE_API_KEY", "")

BASE_URL      = "https://www.talabat.com/_next/data/manifests"
HEADERS       = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}
REQUEST_DELAY  = 0.5
MAX_RETRIES    = 3
PRICE_BATCH_SZ = 50
LOG_EVERY      = 50
STATUS_PATH    = "/var/log/angry-shopper/status.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

_scraper     = cloudscraper.create_scraper()
_proxy_cycle: "itertools.cycle | None" = None
_status:      dict[str, Any] = {}
_run_started: datetime = datetime.now(timezone.utc)
_vendor_stats: dict[str, dict] = {}   # vendor_name → {checked, found, total}


def _write_status() -> None:
    try:
        tmp = STATUS_PATH + ".tmp"
        elapsed = (datetime.now(timezone.utc) - _run_started).total_seconds()
        total_found   = sum(v["found"]   for v in _vendor_stats.values())
        total_checked = sum(v["checked"] for v in _vendor_stats.values())
        total_total   = sum(v["total"]   for v in _vendor_stats.values())
        payload = {
            "phase":       "B — cross-vendor price check",
            "run_id":      _status.get("run_id", "phase-b"),
            "started_at":  _run_started.isoformat(),
            "vendors":     _vendor_stats,
            "totals": {
                "checked":     total_checked,
                "found":       total_found,
                "total":       total_total,
                "elapsed_s":   int(elapsed),
                "match_pct":   round(total_found / total_checked * 100, 1) if total_checked else 0,
            },
            "current_product": _status.get("current_product"),
        }
        with open(tmp, "w") as f:
            json.dump(payload, f, default=str)
        os.replace(tmp, STATUS_PATH)
    except Exception as exc:
        log.warning("_write_status failed: %s", exc)


def _get(url: str, params: dict) -> dict:
    last_exc: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        proxies = None
        if _proxy_cycle is not None:
            p = next(_proxy_cycle)
            proxies = {"http": p, "https": p}
        try:
            resp = _scraper.get(url, params=params, headers=HEADERS, proxies=proxies, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_exc = exc
            status = getattr(getattr(exc, "response", None), "status_code", 0)
            if status and status not in (403, 429, 500, 502, 503, 504):
                raise
            if attempt < MAX_RETRIES:
                continue
    raise last_exc  # type: ignore


async def _aget(url: str, params: dict) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, partial(_get, url, params))


async def fetch_detail(branch_id: str, branch_slug: str, slug: str, sku: str) -> dict:
    params = {
        "aid": "8208", "countrySlug": "egypt", "vertical": "grocery",
        "branchId": branch_id, "branchSlug": branch_slug,
        "itemSlug": slug, "itemSku": str(sku),
    }
    data = await _aget(f"{BASE_URL}/grocery-item.json", params)
    return data.get("pageProps", {}).get("initialState", {}).get("item", {})


async def price_check_vendor(
    db: Client,
    vendor_id: str,
    vendor_name: str,
    branch_id: str,
    branch_slug: str,
    branch_db_id: str,
    primary_vendor_id: str,
    run_id: str,
    slug_sku_list: list[tuple[str, str]],
) -> None:
    prefix = f"[{vendor_name}]"

    # Load what we already know for this vendor
    known = {
        r["slug"]: r["id"]
        for r in db.table("products").select("id,slug").eq("vendor_id", vendor_id).execute().data
    }
    log.info("%s price-checking %d slugs, %d already in DB", prefix, len(slug_sku_list), len(known))

    _vendor_stats[vendor_name] = {"checked": 0, "found": 0, "total": len(slug_sku_list), "pct": 0}
    _write_status()

    price_batch: list[dict] = []
    found = 0
    checked = 0
    new_products = 0

    for slug, sku in slug_sku_list:
        await asyncio.sleep(REQUEST_DELAY)
        checked += 1

        try:
            detail = await fetch_detail(branch_id, branch_slug, slug, sku)
        except Exception:
            continue  # 404 or persistent 403 = vendor doesn't carry this

        # Update status on every iteration regardless of match
        _vendor_stats[vendor_name] = {
            "checked": checked, "found": found,
            "total": len(slug_sku_list),
            "pct": round(found / checked * 100, 1) if checked else 0,
        }
        _write_status()

        if not detail or not detail.get("price"):
            continue

        found += 1
        image_url  = detail.get("image")
        product_id = known.get(slug)

        if product_id is None:
            try:
                result = db.table("products").insert({
                    "sku":          str(detail.get("sku", sku)),
                    "title":        detail.get("title", ""),
                    "slug":         slug,
                    "description":  detail.get("description"),
                    "image_url":    image_url,
                    "vendor_id":    vendor_id,
                    "branch_id":    branch_db_id,
                    "subcategory_id": None,
                }).execute()
                product_id = result.data[0]["id"]
                known[slug] = product_id
                new_products += 1
            except Exception as exc:
                log.error("%s insert failed slug=%s: %s", prefix, slug, exc)
                continue

        price_batch.append({
            "product_id":     product_id,
            "vendor_id":      vendor_id,
            "price":          detail.get("price"),
            "original_price": detail.get("originalPrice"),
            "discount":       detail.get("discount"),
            "discount_pct":   detail.get("discountPercentage"),
            "stock_amount":   detail.get("stockAmount"),
            "run_id":         run_id,
        })

        if len(price_batch) >= PRICE_BATCH_SZ:
            db.table("price_history").upsert(
                price_batch, on_conflict="product_id,vendor_id,run_id", ignore_duplicates=True,
            ).execute()
            price_batch.clear()

        _status["current_product"] = {
            "title":     detail.get("title", ""),
            "image_url": detail.get("image"),
        }

        if checked % LOG_EVERY == 0:
            log.info("%s  checked=%d  found=%d (%.0f%%)", prefix, checked, found, found/checked*100)

    if price_batch:
        db.table("price_history").upsert(
            price_batch, on_conflict="product_id,vendor_id,run_id", ignore_duplicates=True,
        ).execute()

    pct = found / len(slug_sku_list) * 100 if slug_sku_list else 0
    log.info(
        "%s DONE — checked=%d  found=%d (%.1f%%)  new_products=%d",
        prefix, checked, found, pct, new_products,
    )


async def run() -> None:
    global _proxy_cycle

    db = create_client(SUPABASE_URL, SUPABASE_KEY)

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
        except Exception as exc:
            log.warning("Could not load proxies: %s", exc)

    # Get all vendors and branches
    vendors  = {v["id"]: v for v in db.table("vendors").select("*").execute().data}
    branches = {b["vendor_id"]: b for b in db.table("branches").select("*").execute().data}

    # Find primary vendor (Talabat Mart)
    primary = next(v for v in vendors.values() if "talabat mart" in v["name"].lower())
    log.info("Primary vendor: %s", primary["name"])

    # Load all primary-vendor slugs + SKUs
    rows = (
        db.table("products")
        .select("slug,sku")
        .eq("vendor_id", primary["id"])
        .execute()
        .data
    )
    slug_sku_list = [(r["slug"], str(r["sku"])) for r in rows]
    log.info("Loaded %d slugs from primary vendor", len(slug_sku_list))

    # Create a run record
    run_id = db.table("scrape_runs").insert({"status": "running"}).execute().data[0]["id"]
    log.info("Run ID: %s", run_id)

    # Run all secondary vendors concurrently
    secondary = [v for v in vendors.values() if v["id"] != primary["id"]]
    tasks = []
    for vendor in secondary:
        branch = branches.get(vendor["id"])
        if not branch:
            log.warning("No branch for %s — skipping", vendor["name"])
            continue
        tasks.append(price_check_vendor(
            db=db,
            vendor_id=vendor["id"],
            vendor_name=vendor["name"],
            branch_id=branch["talabat_branch_id"],
            branch_slug=branch["branch_slug"],
            branch_db_id=branch["id"],
            primary_vendor_id=primary["id"],
            run_id=run_id,
            slug_sku_list=slug_sku_list,
        ))

    await asyncio.gather(*tasks)

    db.table("scrape_runs").update({"status": "done"}).eq("id", run_id).execute()
    log.info("Phase B complete.")


if __name__ == "__main__":
    asyncio.run(run())
