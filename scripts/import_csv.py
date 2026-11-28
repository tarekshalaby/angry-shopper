"""
Import 14,175 products + historical prices from the Airtable CSV export
into Supabase.

Run from project root:
    python scripts/import_csv.py /path/to/Products.csv

What it does:
  1. Loads existing vendors, branches, categories, subcategories from DB
  2. Creates any missing categories / subcategories
  3. For each CSV row × vendor-with-a-price:
       - Inserts the product (skip if slug+vendor_id already exists)
       - Inserts a price_history row tagged run_id = csv-import-2025
  4. Batches all writes → fast
"""

import csv
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone

from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

CSV_PATH    = sys.argv[1] if len(sys.argv) > 1 else "downloads/Products-Complete View (1).csv"
IMPORT_DATE = "2025-09-28T00:00:00+00:00"   # last modified date in CSV
BATCH_SZ    = 200
VENDORS_IN_CSV = ['Talabat Mart', 'Spinneys', 'Metro', 'Gourmet', 'Kheir Zaman']


# ── helpers ───────────────────────────────────────────────────────────────────

def parse_price(raw: str) -> float | None:
    """'EGP 9.95' → 9.95,  '' → None"""
    raw = raw.strip()
    if not raw:
        return None
    m = re.search(r'[\d,]+\.?\d*', raw.replace(',', ''))
    return float(m.group()) if m else None


def extract_image_url(raw: str) -> str | None:
    """'slug (https://...)' → 'https://...'"""
    m = re.search(r'https?://\S+\)', raw)
    if m:
        return m.group().rstrip(')')
    return None


def batched(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i + n]


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    db: Client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])

    # ── 1. Load vendors + branches ────────────────────────────────────────────
    print("Loading vendors and branches…")
    vendor_rows = db.table("vendors").select("*").execute().data
    branch_rows = db.table("branches").select("*").execute().data

    vendor_map: dict[str, str] = {}           # name → vendor.id
    branch_map: dict[str, str] = {}           # vendor.id → branch.id

    for v in vendor_rows:
        vendor_map[v["name"]] = v["id"]
    for b in branch_rows:
        branch_map[b["vendor_id"]] = b["id"]

    print(f"  vendors: {list(vendor_map.keys())}")
    missing = [v for v in VENDORS_IN_CSV if v not in vendor_map]
    if missing:
        print(f"  WARNING — vendors not in DB: {missing}")

    # ── 2. Load / create categories ───────────────────────────────────────────
    print("Loading categories…")
    cat_rows = db.table("categories").select("*").execute().data
    cat_map: dict[str, str] = {r["name"]: r["id"] for r in cat_rows}

    # ── 3. Load / create subcategories ───────────────────────────────────────
    print("Loading subcategories…")
    sub_rows = db.table("subcategories").select("*").execute().data
    # key: (name, category_id) → id
    sub_map: dict[tuple[str, str], str] = {
        (r["name"], r["category_id"]): r["id"] for r in sub_rows
    }

    # ── 4. Load existing products per vendor ──────────────────────────────────
    print("Loading existing products…")
    existing: dict[str, set[str]] = defaultdict(set)   # vendor_id → {slug}
    for v_name, v_id in vendor_map.items():
        slugs = db.table("products").select("slug").eq("vendor_id", v_id).execute().data
        existing[v_id] = {r["slug"] for r in slugs}
    total_existing = sum(len(s) for s in existing.values())
    print(f"  {total_existing} products already in DB")

    # ── 5. Create import scrape_run ───────────────────────────────────────────
    run = db.table("scrape_runs").insert({
        "status": "csv_import",
        "started_at": datetime.now(timezone.utc).isoformat(),
    }).execute().data[0]
    run_id = run["id"]
    print(f"Import run ID: {run_id}")

    # ── 6. Parse CSV ──────────────────────────────────────────────────────────
    print(f"\nReading CSV: {CSV_PATH}")
    with open(CSV_PATH, newline='', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    print(f"  {len(rows)} rows\n")

    # ── 7. Build insert batches ───────────────────────────────────────────────
    new_cats:  list[dict] = []
    new_subs:  list[dict] = []
    prod_batch: list[dict] = []
    price_batch: list[dict] = []

    # Pre-pass: collect missing categories + subcategories
    for row in rows:
        cat_name = row.get("Category", "").strip()
        sub_name = row.get("Subcategory", "").strip()
        if not cat_name:
            continue

        if cat_name not in cat_map:
            slug = cat_name.lower().replace(" & ", "-").replace(" ", "-")
            rec = db.table("categories").insert({
                "name": cat_name, "slug": slug, "scrape": True,
            }).execute().data[0]
            cat_map[cat_name] = rec["id"]
            print(f"  + category: {cat_name}")

        cat_id = cat_map[cat_name]
        if sub_name and (sub_name, cat_id) not in sub_map:
            slug = sub_name.lower().replace(" & ", "-").replace(" ", "-")
            rec = db.table("subcategories").insert({
                "name": sub_name, "slug": slug, "category_id": cat_id,
            }).execute().data[0]
            sub_map[(sub_name, cat_id)] = rec["id"]
            print(f"  + subcategory: {sub_name} under {cat_name}")

    # ── 8. Main insert loop ────────────────────────────────────────────────────
    prods_inserted   = 0
    prices_inserted  = 0
    skipped_existing = 0
    skipped_no_price = 0

    # We'll accumulate product rows, insert in batches, then collect returned IDs
    # Because we need product IDs for price_history, we process vendor-by-vendor

    for v_name in VENDORS_IN_CSV:
        v_id = vendor_map.get(v_name)
        if not v_id:
            print(f"Skipping {v_name} — not in DB")
            continue

        b_id = branch_map.get(v_id)
        print(f"\nProcessing {v_name}…")

        prod_inserts: list[dict]  = []
        price_inserts: list[dict] = []

        for row in rows:
            slug = row.get("Slug", "").strip()
            if not slug:
                continue

            price_raw = row.get(v_name, "").strip()
            price = parse_price(price_raw)
            if price is None:
                skipped_no_price += 1
                continue

            # Product insert (skip if already exists)
            if slug in existing[v_id]:
                skipped_existing += 1
                # Still record a new price for it (need product_id)
                # → handle separately after batch insert
            else:
                cat_name = row.get("Category", "").strip()
                sub_name = row.get("Subcategory", "").strip()
                cat_id   = cat_map.get(cat_name)
                sub_id   = sub_map.get((sub_name, cat_id)) if cat_id else None
                image_url = extract_image_url(row.get("Image", ""))
                title    = row.get("Title", "").strip()
                sku      = row.get("SKU", "").strip()
                desc     = row.get("Description", "").strip() or None

                prod_inserts.append({
                    "slug":         slug,
                    "sku":          sku,
                    "title":        title,
                    "description":  desc,
                    "image_url":    image_url,
                    "vendor_id":    v_id,
                    "branch_id":    b_id,
                    "subcategory_id": sub_id,
                })

        # Deduplicate prod_inserts by slug (CSV can have same slug twice)
        seen_slugs: set[str] = set()
        deduped: list[dict] = []
        for p in prod_inserts:
            if p["slug"] not in seen_slugs:
                seen_slugs.add(p["slug"])
                deduped.append(p)
        prod_inserts = deduped

        # Upsert new products (ignore_duplicates handles any remaining conflicts)
        slug_to_id: dict[str, str] = {}
        if prod_inserts:
            for chunk in batched(prod_inserts, BATCH_SZ):
                result = db.table("products").upsert(
                    chunk,
                    on_conflict="slug,vendor_id",
                    ignore_duplicates=False,   # update title/image on conflict
                ).execute()
                for r in result.data:
                    slug_to_id[r["slug"]] = r["id"]
                    existing[v_id].add(r["slug"])
                prods_inserted += len(chunk)
                print(f"  inserted/updated {prods_inserted} products…", end="\r")

        # Also load IDs for already-existing products (needed for price_history)
        already_existing_slugs = [
            row.get("Slug","").strip() for row in rows
            if row.get(v_name,"").strip() and row.get("Slug","").strip() in existing[v_id]
            and row.get("Slug","").strip() not in slug_to_id
        ]
        if already_existing_slugs:
            # Batch fetch by slug
            for chunk in batched(already_existing_slugs, 400):
                res = db.table("products").select("id,slug").eq("vendor_id", v_id).in_("slug", chunk).execute()
                for r in res.data:
                    slug_to_id[r["slug"]] = r["id"]

        print(f"  {v_name}: {len(slug_to_id)} products resolved")

        # Build price_history rows
        for row in rows:
            slug  = row.get("Slug","").strip()
            price = parse_price(row.get(v_name,"").strip())
            if not slug or price is None:
                continue
            pid = slug_to_id.get(slug)
            if not pid:
                continue
            price_inserts.append({
                "product_id":     pid,
                "vendor_id":      v_id,
                "price":          price,
                "original_price": price,  # no historical discount data
                "discount":       0,
                "discount_pct":   0,
                "stock_amount":   None,
                "run_id":         run_id,
                "scraped_at":     IMPORT_DATE,
            })

        # Batch-insert prices
        for chunk in batched(price_inserts, BATCH_SZ):
            db.table("price_history").upsert(
                chunk,
                on_conflict="product_id,vendor_id,run_id",
                ignore_duplicates=True,
            ).execute()
            prices_inserted += len(chunk)

        print(f"  {v_name}: {len(price_inserts)} prices recorded")

    # ── 9. Finish run ──────────────────────────────────────────────────────────
    db.table("scrape_runs").update({
        "status":      "done",
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", run_id).execute()

    print(f"""
╔══════════════════════════════════════╗
  Import complete
  Products inserted : {prods_inserted:>6,}
  Prices recorded   : {prices_inserted:>6,}
  Already existed   : {skipped_existing:>6,} (skipped insert)
╚══════════════════════════════════════╝""")


if __name__ == "__main__":
    main()
