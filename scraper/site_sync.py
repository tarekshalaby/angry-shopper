"""
Push what the website shows into its own database (Cloudflare D1, through the site's /api/sync).

The site never reads Supabase: crawlers walking ~35k product pages used up the free plan's 5 GB
of egress in December 2026 and Supabase cut the project off. Every push is a diff against what
D1 really holds, so a push that failed half-way is repaired by the next run.

Env: SITE_SYNC_TOKEN (the Worker's SYNC_TOKEN secret), SITE_SYNC_URL (defaults to production).
"""

import logging
import os
import time
from typing import Any

import httpx
from supabase import Client

from store_db import fetch_all

log = logging.getLogger("site_sync")

DEFAULT_URL = "https://theangryshopper.com/api/sync"
CHUNK = 400            # rows per request (the endpoint takes up to 900; catalog rows are ~3 KB)
ATTEMPTS = 4


class Site:
    def __init__(self, url: str, token: str) -> None:
        self.url = url
        self.client = httpx.Client(
            timeout=120,
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "AngryShopper-sync/1.0 (+https://theangryshopper.com)",
            },
        )

    def _call(self, method: str, **kwargs: Any) -> Any:
        for attempt in range(1, ATTEMPTS + 1):
            try:
                r = self.client.request(method, self.url, **kwargs)
                if r.status_code < 500:
                    r.raise_for_status()
                    return r.json()
                raise httpx.HTTPStatusError(f"{r.status_code}: {r.text[:200]}", request=r.request, response=r)
            except httpx.HTTPStatusError as e:
                if e.response.status_code < 500 or attempt == ATTEMPTS:
                    raise
                log.warning("Site sync %s failed (%s), retry %d", method, e, attempt)
            except httpx.TransportError as e:
                if attempt == ATTEMPTS:
                    raise
                log.warning("Site sync %s failed (%r), retry %d", method, e, attempt)
            time.sleep(5 * attempt)
        raise AssertionError("unreachable")

    def get(self, table: str) -> dict[str, Any]:
        return self._call("GET", params={"table": table})

    def post(self, table: str, upsert: list[dict[str, Any]] | None = None,
             delete: list[Any] | None = None, replace: bool = False) -> None:
        upsert, delete = upsert or [], delete or []
        if replace:
            # One request, so the table is never seen half-filled.
            self._call("POST", json={"table": table, "upsert": upsert, "replace": True})
            return
        for start in range(0, len(delete), CHUNK):
            self._call("POST", json={"table": table, "delete": delete[start:start + CHUNK]})
        for start in range(0, len(upsert), CHUNK):
            self._call("POST", json={"table": table, "upsert": upsert[start:start + CHUNK]})


def connect() -> Site | None:
    token = os.environ.get("SITE_SYNC_TOKEN")
    if not token:
        log.warning("SITE_SYNC_TOKEN is not set: the website's data is not updated")
        return None
    return Site(os.environ.get("SITE_SYNC_URL") or DEFAULT_URL, token)


CATALOG_COLUMNS = (
    "key", "num", "slug", "title", "brand", "image_url", "aisle", "shelf", "size_label", "vendors",
    "n_stores", "best_price", "best_vendor", "max_price", "saving", "saving_pct", "unit_price", "unit",
    "sale_pct", "sale_vendor", "drop_pct", "drop_amount", "drop_vendor", "drop_at", "rise_pct", "rise_at",
    "offers", "gap_score", "sale_score", "drop_score", "first_seen_at", "nb_any", "nb_multi", "content_hash",
)


def push(site: Site, db: Client, vendors: dict[str, str], rows: list[dict[str, Any]],
         product_groups: dict[int, str], site_stats: dict[str, Any]) -> None:
    """
    rows: catalog rows (with content_hash); product_groups: num → catalog key for every product
    in a listed item; site_stats: key → JSON value (overview, stores, freshness). The overview goes
    last: the site treats its presence as "data loaded".
    """
    # Neighbourhoods and coverage are small: replace them whole.
    hoods = [n for n in db.table("neighbourhoods").select("id,slug,name,name_ar,zone,lat,lon").execute().data
             if n["id"] is not None]
    site.post("neighbourhoods", hoods, replace=True)
    coverage = [
        {"neighbourhood": c["neighbourhood"], "vendor": vendors[c["vendor_id"]], "branch_mask": str(c["branch_mask"])}
        for c in fetch_all(db, "coverage", "neighbourhood,vendor_id,branch_mask", key="neighbourhood")
        if c["vendor_id"] in vendors
    ]
    site.post("coverage", coverage, replace=True)

    held = site.get("catalog")["rows"]
    changed = [{c: r.get(c) for c in CATALOG_COLUMNS} for r in rows if held.get(r["key"]) != r["content_hash"]]
    keep = {r["key"] for r in rows}
    stale = [k for k in held if k not in keep]
    site.post("catalog", changed, stale)
    log.info("Site catalog: %d rows written, %d removed, %d unchanged", len(changed), len(stale), len(rows) - len(changed))

    held_groups = {int(k): v for k, v in site.get("product_groups")["rows"].items()}
    group_rows = [{"num": n, "key": k} for n, k in product_groups.items() if held_groups.get(n) != k]
    gone = [n for n in held_groups if n not in product_groups]
    site.post("product_groups", group_rows, gone)
    log.info("Site product links: %d written, %d removed", len(group_rows), len(gone))

    # Price history only grows (change-only rows, ids in insert order): send what's new.
    max_id = int(site.get("price_history")["max_id"] or 0)
    history = [
        {"id": h["id"], "product_id": h["product_id"], "price": float(h["price"]), "scraped_at": h["scraped_at"]}
        for h in fetch_all(db, "price_history", "id,product_id,price,scraped_at", id=("gt", max_id))
    ]
    site.post("price_history", history)
    log.info("Site price history: %d new rows", len(history))

    order = sorted(site_stats, key=lambda k: k == "overview")
    site.post("site_stats", [{"key": k, "value": site_stats[k]} for k in order])
    log.info("Site stats updated (%s)", ", ".join(order))
