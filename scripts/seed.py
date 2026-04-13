"""
Seed script — loads vendors, branches, categories, and subcategories
from the source CSVs into Supabase.

Usage:
    python scripts/seed.py

Expects these CSVs in the paths below (edit if yours differ):
    ~/Downloads/Vendors-Grid view (2).csv
    ~/Downloads/Branches-Grid view (1).csv
    ~/Downloads/Categories-All Categories (1).csv
    ~/Downloads/Subcategories-Grid view (1).csv

Environment variables (from .env):
    SUPABASE_URL
    SUPABASE_KEY  ← service role key
"""

import csv
import os
import sys
from pathlib import Path
from typing import Any

# Some CSVs have cells with thousands of product names; raise the limit.
csv.field_size_limit(10_000_000)

from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]

# ── CSV paths ──────────────────────────────────────────────────────────────────

DOWNLOADS = Path.home() / "Downloads"

CSV_VENDORS      = DOWNLOADS / "Vendors-Grid view (2).csv"
CSV_BRANCHES     = DOWNLOADS / "Branches-Grid view (1).csv"
CSV_CATEGORIES   = DOWNLOADS / "Categories-All Categories (1).csv"
CSV_SUBCATEGORIES = DOWNLOADS / "Subcategories-Grid view (1).csv"

# ── helpers ───────────────────────────────────────────────────────────────────

def read_csv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def slugify_vendor(name: str) -> str:
    """Derive a stable vendor slug from the vendor name."""
    return name.lower().replace(" ", "-").replace("&", "and")


# ── seed functions ────────────────────────────────────────────────────────────

def seed_vendors(db: Client) -> dict[str, str]:
    """Insert vendors. Returns {name: id} mapping."""
    rows = read_csv(CSV_VENDORS)
    vendor_id_by_name: dict[str, str] = {}

    for row in rows:
        name = row["Name"].strip()
        slug = slugify_vendor(name)

        result = (
            db.table("vendors")
            .upsert({"name": name, "slug": slug}, on_conflict="slug")
            .execute()
        )
        record = result.data[0]
        vendor_id_by_name[name] = record["id"]
        print(f"  vendor: {name} ({record['id']})")

    return vendor_id_by_name


def seed_branches(db: Client, vendor_id_by_name: dict[str, str]) -> None:
    """Insert branches. Matches each branch to its vendor by name."""
    rows = read_csv(CSV_BRANCHES)

    for row in rows:
        branch_name  = row["Name"].strip()
        vendor_name  = row["Vendor"].strip()
        branch_slug  = row["Branch Slug"].strip()
        branch_id_str = row["Branch ID"].strip()

        vendor_id = vendor_id_by_name.get(vendor_name)
        if vendor_id is None:
            print(f"  [WARN] branch '{branch_name}': unknown vendor '{vendor_name}', skipping")
            continue

        db.table("branches").upsert(
            {
                "vendor_id":         vendor_id,
                "name":              branch_name,
                "talabat_branch_id": branch_id_str,
                "branch_slug":       branch_slug,
            },
            on_conflict="vendor_id,talabat_branch_id",
        ).execute()
        print(f"  branch: {branch_name} (vendor={vendor_name}, id={branch_id_str})")


def seed_categories(db: Client) -> dict[str, str]:
    """Insert categories. Returns {name: id} mapping."""
    rows = read_csv(CSV_CATEGORIES)
    category_id_by_name: dict[str, str] = {}

    for row in rows:
        name = row["Name"].strip()
        slug = row["Slug"].strip()

        if not slug:
            print(f"  [WARN] category '{name}' has no slug, skipping")
            continue

        result = (
            db.table("categories")
            .upsert(
                {"name": name, "slug": slug, "scrape": True},
                on_conflict="slug",
            )
            .execute()
        )
        record = result.data[0]
        category_id_by_name[name] = record["id"]
        print(f"  category: {name} ({record['id']})")

    return category_id_by_name


def seed_subcategories(db: Client, category_id_by_name: dict[str, str]) -> None:
    """Insert subcategories. Deduplicates by (category_id, slug)."""
    rows = read_csv(CSV_SUBCATEGORIES)

    seen: set[tuple[str, str]] = set()

    for row in rows:
        name          = row["Name"].strip()
        slug          = row["Slug"].strip()
        category_name = row["Category"].strip().strip('"')  # CSV may quote commas

        if not slug:
            print(f"  [WARN] subcategory '{name}' has no slug, skipping")
            continue

        category_id = category_id_by_name.get(category_name)
        if category_id is None:
            print(f"  [WARN] subcategory '{name}': unknown category '{category_name}', skipping")
            continue

        key = (category_id, slug)
        if key in seen:
            continue
        seen.add(key)

        db.table("subcategories").upsert(
            {"category_id": category_id, "name": name, "slug": slug},
            on_conflict="category_id,slug",
        ).execute()
        print(f"  subcategory: {name} → {category_name}")


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    db = create_client(SUPABASE_URL, SUPABASE_KEY)

    print("\n=== Seeding vendors ===")
    vendor_id_by_name = seed_vendors(db)

    print("\n=== Seeding branches ===")
    seed_branches(db, vendor_id_by_name)

    print("\n=== Seeding categories ===")
    category_id_by_name = seed_categories(db)

    print("\n=== Seeding subcategories ===")
    seed_subcategories(db, category_id_by_name)

    print("\nDone.")


if __name__ == "__main__":
    main()
