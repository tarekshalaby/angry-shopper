"""Shared persistence for all store scrapers: upsert current state, log price changes."""

import hashlib
import logging
import time
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

import httpx
from postgrest import ReturnMethod
from postgrest.exceptions import APIError
from supabase import Client

log = logging.getLogger(__name__)

DB_BATCH = 250
MIN_BATCH = 25


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def fetch_all(db: Client, table: str, columns: str, key: str = "id", page: int = 1000,
              **filters: Any) -> list[dict[str, Any]]:
    """Read a whole table with keyset pagination (OFFSET gets slow and times out on large tables)."""
    rows: list[dict[str, Any]] = []
    last: Any = None
    while True:
        q = db.table(table).select(columns).order(key).limit(page)
        for col, (op, val) in filters.items():
            q = getattr(q, op)(col, val)
        if last is not None:
            q = q.gt(key, last)
        try:
            batch = with_retries(lambda: q.execute().data)
        except APIError as e:
            # A cold or throttled disk makes big pages time out: read smaller pages instead.
            if e.code != "57014" or page <= 100:
                raise
            page //= 2
            log.warning("Reading %s timed out, continuing with pages of %d", table, page)
            continue
        rows.extend(batch)
        if len(batch) < page:
            return rows
        last = batch[-1][key]


def with_retries(call: Callable[[], Any], attempts: int = 4) -> Any:
    """Retry transient network errors and statement timeouts with backoff."""
    for attempt in range(1, attempts + 1):
        try:
            return call()
        except (httpx.HTTPError, APIError) as e:
            if isinstance(e, APIError) and e.code != "57014":
                raise
            if attempt == attempts:
                raise
            log.warning("Database call failed (%s), retry %d/%d", e, attempt, attempts - 1)
            time.sleep(10 * attempt)
    raise AssertionError("unreachable")


# Only mark products delisted if the scrape saw most of what was listed before;
# a partial scrape (site errors) must not wipe out a store's catalogue.
MIN_SEEN_RATIO = 0.9
ID_CHUNK = 150


def load_existing(db: Client, vendor_id: str) -> dict[str, dict[str, Any]]:
    # row_hash (a generated column, migration 009) stands in for the compared fields,
    # so this reads ~40 bytes a product instead of the whole row.
    rows = fetch_all(db, "products", "id,sku,delisted_at,price,original_price,row_hash,branch_mask",
                     vendor_id=("eq", vendor_id))
    return {r["sku"]: r for r in rows}


def listed_skus(db: Client, vendor_id: str) -> list[str]:
    return [r["sku"] for r in fetch_all(db, "products", "id,sku", vendor_id=("eq", vendor_id),
                                        delisted_at=("is_", "null"))]


def _money(v: Any) -> str:
    """Format a price the way Postgres prints numeric(10, 2): PostgREST receives the float's
    repr and rounds half away from zero."""
    if v is None:
        return ""
    return str(Decimal(repr(float(v))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def row_hash(item: dict[str, Any]) -> str:
    """Python twin of products.row_hash (supabase/migrations/009_row_hash.sql)."""
    parts = [item.get(f) or "" for f in ("title", "barcode", "brand", "category", "subcategory",
                                          "url", "image_url")]
    parts += [_money(item.get("price")), _money(item.get("original_price")),
              "true" if item.get("in_stock", True) else "false"]
    return hashlib.md5("\x1f".join(parts).encode()).hexdigest()[:16]


def price_changed(old: dict[str, Any] | None, new: dict[str, Any]) -> bool:
    if old is None or old["price"] is None:
        return True
    return (
        abs(float(old["price"]) - new["price"]) > 0.001
        or abs(float(old["original_price"] or 0) - new["original_price"]) > 0.001
    )


def differs(old: dict[str, Any], new: dict[str, Any]) -> bool:
    # branch_mask (per-branch stock) sits outside row_hash; stores without branches don't send it.
    if "branch_mask" in new and old.get("branch_mask") != new["branch_mask"]:
        return True
    return old.get("row_hash") != row_hash(new)


def split_on_timeout(write: Callable[[list[dict[str, Any]]], list[Any]],
                     rows: list[dict[str, Any]]) -> list[Any]:
    """Run a batch write; on a statement timeout (free-tier compute), split it in half and retry."""
    try:
        return with_retries(lambda: write(rows), attempts=2)
    except APIError as e:
        if e.code != "57014" or len(rows) <= MIN_BATCH:
            raise
        log.warning("Write of %d rows timed out, retrying in halves", len(rows))
        mid = len(rows) // 2
        return split_on_timeout(write, rows[:mid]) + split_on_timeout(write, rows[mid:])


def upsert_products(db: Client, rows: list[dict[str, Any]]) -> None:
    # returning=minimal: echoing every written row back cost database egress for nothing.
    split_on_timeout(
        lambda batch: [db.table("products").upsert(batch, on_conflict="vendor_id,sku",
                                                   returning=ReturnMethod.minimal).execute()],
        rows,
    )


def product_ids(db: Client, vendor_id: str, skus: list[str]) -> dict[str, str]:
    """sku → products.id for products just inserted."""
    out: dict[str, str] = {}
    for start in range(0, len(skus), ID_CHUNK):
        chunk = skus[start:start + ID_CHUNK]
        rows = with_retries(lambda: db.table("products").select("id,sku").eq("vendor_id", vendor_id)
                            .in_("sku", chunk).execute().data)
        out.update({r["sku"]: r["id"] for r in rows})
    return out


def save_products(db: Client, label: str, vendor_id: str, items: list[dict[str, Any]], gaps: list[str]) -> int:
    """
    Write only what changed: new products, products whose details changed, and products
    that came back after being delisted. Log a price_history row for every new product or
    price change, and mark products the store no longer lists, unless there are parts of the
    store this scrape couldn't read (gaps): what's missing may be there. Returns the number of
    price changes.

    Each item needs: sku, title, price, original_price; optional: barcode, brand, category,
    subcategory, url, image_url, in_stock, branch_mask.
    """
    existing = load_existing(db, vendor_id)
    now = utcnow()
    changed_price = {i["sku"] for i in items if price_changed(existing.get(i["sku"]), i)}
    to_write = [
        i for i in items
        if (old := existing.get(i["sku"])) is None or old["delisted_at"] or differs(old, i)
    ]

    sku_to_id = {sku: r["id"] for sku, r in existing.items()}
    rows = [{**i, "vendor_id": vendor_id, "last_seen_at": now, "delisted_at": None} for i in to_write]
    for start in range(0, len(rows), DB_BATCH):
        upsert_products(db, rows[start:start + DB_BATCH])
    sku_to_id.update(product_ids(db, vendor_id, [i["sku"] for i in to_write if i["sku"] not in sku_to_id]))

    history = [
        {
            "product_id": sku_to_id[i["sku"]],
            "vendor_id": vendor_id,
            "price": i["price"],
            "original_price": i["original_price"],
            "scraped_at": now,
        }
        for i in items if i["sku"] in changed_price and i["sku"] in sku_to_id
    ]
    for start in range(0, len(history), DB_BATCH):
        batch = history[start:start + DB_BATCH]
        with_retries(lambda: db.table("price_history").insert(batch, returning=ReturnMethod.minimal).execute())

    seen = {i["sku"] for i in items}
    listed = [r for r in existing.values() if not r["delisted_at"]]
    gone = [r["id"] for r in listed if r["sku"] not in seen]
    if gone and gaps:
        log.warning("[%s] %d products weren't seen, but %d parts of the store weren't read (%s…); not delisting anything",
                    label, len(gone), len(gaps), gaps[0])
        gone = []
    elif gone and len(seen) < MIN_SEEN_RATIO * len(listed):
        log.warning("[%s] only saw %d of %d listed products; not delisting anything",
                    label, len(seen), len(listed))
        gone = []
    for start in range(0, len(gone), ID_CHUNK):
        chunk = gone[start:start + ID_CHUNK]
        with_retries(lambda: db.table("products").update({"delisted_at": now}).in_("id", chunk).execute())

    log.info("[%s] %d products: %d written, %d price changes (%d new), %d delisted",
             label, len(items), len(rows), len(history), len(set(seen) - set(existing)), len(gone))
    return len(history)


def start_run(db: Client, vendor_id: str) -> str:
    return db.table("scrape_runs").insert({"vendor_id": vendor_id}).execute().data[0]["id"]


def last_success(db: Client, vendor_id: str) -> datetime | None:
    """When this store's last successful scrape finished (None if there is none)."""
    rows = with_retries(lambda: (
        db.table("scrape_runs").select("finished_at").eq("vendor_id", vendor_id).eq("status", "done")
        .order("finished_at", desc=True).limit(1).execute().data
    ))
    return datetime.fromisoformat(rows[0]["finished_at"].replace("Z", "+00:00")) if rows else None


def finish_run(
    db: Client, run_id: str, *, products_seen: int = 0, price_changes: int = 0, error: str | None = None
) -> None:
    # Some exceptions (httpx timeouts) have an empty message: still an error.
    failed = error is not None
    db.table("scrape_runs").update({
        "status": "error" if failed else "done",
        "finished_at": utcnow(),
        "products_seen": products_seen,
        "price_changes": price_changes,
        "error": (error or "unknown error")[:1000] if failed else None,
    }).eq("id", run_id).execute()
