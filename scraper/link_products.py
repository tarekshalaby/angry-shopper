"""
Cross-vendor product linker.

Compares products across DIFFERENT vendors and links the ones that represent
the same real-world product (e.g. "Juhayna Milk 1L" at Talabat Mart and at Metro).

Matching tiers:
  1. Exact normalised title match          → confidence 1.0
  2. Token Jaccard similarity ≥ threshold  → confidence = similarity
     (brand guard: first token must match to avoid cross-brand false positives)
  3. Below threshold — skipped

Usage:
    python scraper/link_products.py [--dry-run] [--clear]

    --clear   Deletes ALL existing product_links before running (recommended on first run)
    --dry-run  Prints matches without writing to DB
"""

import argparse
import logging
import os
import re
import sys
from itertools import combinations

from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("linker")

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]

# Only link above this Jaccard similarity (AND first token must match)
AUTO_LINK_THRESHOLD = 0.60
BATCH_SIZE          = 200


# ── Text normalisation ────────────────────────────────────────────────────────

def normalise(text: str) -> str:
    """Lowercase; normalise units; strip punctuation; collapse whitespace."""
    t = text.lower()
    t = re.sub(r"\b(\d+)\s*ml\b",   r"\1ml",  t)
    t = re.sub(r"\b(\d+)\s*gm?\b",  r"\1g",   t)
    t = re.sub(r"\b(\d+)\s*kg\b",   r"\1kg",  t)
    t = re.sub(r"\b(\d+)\s*ltr?\b", r"\1l",   t)
    t = re.sub(r"\b(\d+)\s*l\b",    r"\1l",   t)
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def token_set(text: str) -> frozenset[str]:
    return frozenset(normalise(text).split())


def jaccard(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# ── DB helpers ────────────────────────────────────────────────────────────────

def load_vendors(db: Client) -> list[dict]:
    return db.table("vendors").select("id,name").execute().data


def load_products_for_vendor(db: Client, vendor_id: str) -> list[dict]:
    """Return all products for a vendor, paginated."""
    results: list[dict] = []
    offset = 0
    while True:
        rows = (
            db.table("products")
            .select("id,sku,title,vendor_id")
            .eq("vendor_id", vendor_id)
            .offset(offset)
            .limit(1000)
            .execute()
            .data
        )
        results.extend(rows)
        if len(rows) < 1000:
            break
        offset += 1000
    return results


def flush_links(db: Client, batch: list[dict], dry_run: bool) -> None:
    if not batch:
        return
    if dry_run:
        for row in batch[:3]:
            log.info("  [dry-run] would insert: %s", row)
        if len(batch) > 3:
            log.info("  [dry-run] … and %d more", len(batch) - 3)
        return
    db.table("product_links").upsert(
        batch,
        on_conflict="product_a_id,product_b_id",
    ).execute()


# ── Linker ────────────────────────────────────────────────────────────────────

def match_vendors(
    products_a: list[dict],
    products_b: list[dict],
    name_a: str,
    name_b: str,
) -> list[dict]:
    """
    Find matching products between two vendors.
    Returns list of link rows ready to insert.
    """
    # Build lookup structures for set B
    b_by_norm: dict[str, dict] = {}
    b_tokens:  list[tuple[frozenset, dict]] = []
    for p in products_b:
        norm = normalise(p["title"])
        b_by_norm[norm] = p
        b_tokens.append((token_set(p["title"]), p))

    batch:  list[dict] = []
    stats = {"exact": 0, "fuzzy": 0, "skipped": 0}

    for p_a in products_a:
        norm_a   = normalise(p_a["title"])
        toks_a   = token_set(p_a["title"])
        brand_a  = norm_a.split()[0] if norm_a else ""
        matched  = None
        method   = ""
        confidence = 0.0

        # Tier 1: exact normalised name
        if norm_a in b_by_norm:
            matched    = b_by_norm[norm_a]
            method     = "name_exact"
            confidence = 1.0
            stats["exact"] += 1

        # Tier 2: Jaccard fuzzy with brand guard
        if matched is None:
            best_score = 0.0
            best_p     = None
            for t_toks, t_p in b_tokens:
                t_norm  = normalise(t_p["title"])
                t_brand = t_norm.split()[0] if t_norm else ""
                if t_brand != brand_a:
                    continue   # brand guard
                score = jaccard(toks_a, t_toks)
                if score > best_score:
                    best_score = score
                    best_p     = t_p
            if best_score >= AUTO_LINK_THRESHOLD:
                matched    = best_p
                method     = "name_fuzzy"
                confidence = round(best_score, 4)
                stats["fuzzy"] += 1
            else:
                stats["skipped"] += 1
                continue

        # Canonical ordering: smaller UUID always goes in product_a_id
        a_id, b_id = sorted([p_a["id"], matched["id"]])
        batch.append({
            "product_a_id": a_id,
            "product_b_id": b_id,
            "confidence":   confidence,
            "match_method": method,
        })

    log.info(
        "  %s × %s → exact=%d  fuzzy=%d  skipped=%d  links=%d",
        name_a, name_b,
        stats["exact"], stats["fuzzy"], stats["skipped"],
        stats["exact"] + stats["fuzzy"],
    )
    return batch


def run(dry_run: bool = False, clear: bool = False) -> None:
    db = create_client(SUPABASE_URL, SUPABASE_KEY)

    if clear and not dry_run:
        log.info("Clearing all existing product_links…")
        # Delete all rows (use a condition that's always true)
        db.table("product_links").delete().gt("confidence", -1).execute()
        log.info("Cleared.")

    # Load all vendors and their products
    vendors = load_vendors(db)
    log.info("Vendors: %s", [v["name"] for v in vendors])

    vendor_products: dict[str, list[dict]] = {}
    for v in vendors:
        log.info("Loading products for %s…", v["name"])
        products = load_products_for_vendor(db, v["id"])

        # For Metro: only use 'metro-XXXX' SKUs as the canonical set.
        # The metro-via-Talabat duplicates have non-metro SKUs; comparing
        # against those would create duplicate same-store comparisons.
        if "metro" in v["name"].lower():
            direct = [p for p in products if p["sku"].startswith("metro-")]
            log.info(
                "  %d total Metro products → using %d metro-direct (sku=metro-*)",
                len(products), len(direct),
            )
            vendor_products[v["id"]] = {"name": v["name"], "products": direct}
        else:
            log.info("  %d products", len(products))
            vendor_products[v["id"]] = {"name": v["name"], "products": products}

    # Compare every pair of DIFFERENT vendors
    total_new = 0
    vendor_ids = [v["id"] for v in vendors]

    for v_a_id, v_b_id in combinations(vendor_ids, 2):
        v_a = vendor_products[v_a_id]
        v_b = vendor_products[v_b_id]
        if not v_a["products"] or not v_b["products"]:
            continue

        log.info(
            "Matching %s (%d) × %s (%d)…",
            v_a["name"], len(v_a["products"]),
            v_b["name"], len(v_b["products"]),
        )

        batch = match_vendors(
            v_a["products"], v_b["products"],
            v_a["name"],     v_b["name"],
        )

        # Deduplicate within batch (same product might fuzzy-match multiple times)
        seen_pairs: set[tuple[str, str]] = set()
        unique_batch = []
        for row in batch:
            pair = (row["product_a_id"], row["product_b_id"])
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                unique_batch.append(row)

        # Flush in chunks
        for i in range(0, len(unique_batch), BATCH_SIZE):
            flush_links(db, unique_batch[i:i + BATCH_SIZE], dry_run)

        total_new += len(unique_batch)
        log.info("  Subtotal links so far: %d", total_new)

    log.info(
        "Done — %d total new links%s",
        total_new,
        " (dry run — nothing written)" if dry_run else "",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print matches without writing to DB",
    )
    parser.add_argument(
        "--clear", action="store_true",
        help="Delete all existing links before running",
    )
    args = parser.parse_args()
    run(dry_run=args.dry_run, clear=args.clear)
