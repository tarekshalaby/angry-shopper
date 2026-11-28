"""Shared persistence for all store scrapers: upsert current state, log price changes."""

import logging
from datetime import datetime, timezone
from typing import Any, Callable

from postgrest.exceptions import APIError
from supabase import Client

log = logging.getLogger(__name__)

DB_BATCH = 250
MIN_BATCH = 25


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_existing(db: Client, vendor_id: str) -> dict[str, dict[str, Any]]:
    existing: dict[str, dict[str, Any]] = {}
    start = 0
    while True:
        rows = (
            db.table("products").select("id,sku,price,original_price")
            .eq("vendor_id", vendor_id).order("id").range(start, start + 999).execute().data
        )
        for r in rows:
            existing[r["sku"]] = r
        if len(rows) < 1000:
            return existing
        start += 1000


def price_changed(old: dict[str, Any] | None, new: dict[str, Any]) -> bool:
    if old is None or old["price"] is None:
        return True
    return (
        abs(float(old["price"]) - new["price"]) > 0.001
        or abs(float(old["original_price"] or 0) - new["original_price"]) > 0.001
    )


def split_on_timeout(write: Callable[[list[dict[str, Any]]], list[Any]],
                     rows: list[dict[str, Any]]) -> list[Any]:
    """Run a batch write; on a statement timeout (free-tier compute), split it in half and retry."""
    try:
        return write(rows)
    except APIError as e:
        if e.code != "57014" or len(rows) <= MIN_BATCH:
            raise
        log.warning("Write of %d rows timed out, retrying in halves", len(rows))
        mid = len(rows) // 2
        return split_on_timeout(write, rows[:mid]) + split_on_timeout(write, rows[mid:])


def upsert_products(db: Client, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return split_on_timeout(
        lambda batch: db.table("products").upsert(batch, on_conflict="vendor_id,sku").execute().data, rows
    )


def save_products(db: Client, label: str, vendor_id: str, items: list[dict[str, Any]]) -> int:
    """
    Upsert products (keyed by vendor_id + sku) and insert a price_history row for
    every product that is new or whose price changed. Returns the number of changes.

    Each item needs: sku, title, price, original_price; optional: barcode, category,
    url, image_url, in_stock.
    """
    existing = load_existing(db, vendor_id)
    now = utcnow()
    changed = {i["sku"] for i in items if price_changed(existing.get(i["sku"]), i)}

    rows = [{**i, "vendor_id": vendor_id, "last_seen_at": now} for i in items]
    sku_to_id: dict[str, str] = {}
    for start in range(0, len(rows), DB_BATCH):
        for r in upsert_products(db, rows[start:start + DB_BATCH]):
            sku_to_id[r["sku"]] = r["id"]

    history = [
        {
            "product_id": sku_to_id[i["sku"]],
            "vendor_id": vendor_id,
            "price": i["price"],
            "original_price": i["original_price"],
            "scraped_at": now,
        }
        for i in items if i["sku"] in changed and i["sku"] in sku_to_id
    ]
    for start in range(0, len(history), DB_BATCH):
        db.table("price_history").insert(history[start:start + DB_BATCH]).execute()

    log.info("[%s] saved %d products, %d price changes (%d new)",
             label, len(rows), len(history), len(set(sku_to_id) - set(existing)))
    return len(history)


def start_run(db: Client, vendor_id: str) -> str:
    return db.table("scrape_runs").insert({"vendor_id": vendor_id}).execute().data[0]["id"]


def finish_run(
    db: Client, run_id: str, *, products_seen: int = 0, price_changes: int = 0, error: str | None = None
) -> None:
    db.table("scrape_runs").update({
        "status": "error" if error else "done",
        "finished_at": utcnow(),
        "products_seen": products_seen,
        "price_changes": price_changes,
        "error": error[:1000] if error else None,
    }).eq("id", run_id).execute()
