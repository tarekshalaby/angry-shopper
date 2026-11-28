"""
Links products that are the same real-world item at different stores.

  1. Barcode: products sharing a GTIN across vendors (one product per vendor).
  2. Title:   products without a cross-store barcode match (e.g. all of Metro) are
              matched to the most similar product at another vendor — same first word,
              same pack size and numbers, and token Jaccard >= TITLE_THRESHOLD.

Rebuilds the whole product_links table each run, then sets products.group_id so
every product in a linked cluster shares one id.

Usage:
    python scraper/link_products.py [--dry-run]
"""

import argparse
import logging
import os
import re
import sys
from collections import defaultdict
from typing import Any

from dotenv import load_dotenv
from supabase import Client, create_client

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("linker")
logging.getLogger("httpx").setLevel(logging.WARNING)

TITLE_THRESHOLD = 0.8
DB_BATCH = 500
GROUP_BATCH = 5000

UNIT_FACTORS = {"ml": ("ml", 1), "l": ("ml", 1000), "ltr": ("ml", 1000), "liter": ("ml", 1000),
                "litre": ("ml", 1000), "g": ("g", 1), "gm": ("g", 1), "gr": ("g", 1), "kg": ("g", 1000)}
SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ml|ltr|liter|litre|l|kg|gm|gr|g)\b")
STOPWORDS = {"the", "and", "with", "of", "pack", "pcs", "pc", "piece", "pieces"}


# ── text ──────────────────────────────────────────────────────────────────────

def sizes(title: str) -> frozenset[str]:
    out = set()
    for num, unit in SIZE_RE.findall(title.lower()):
        base, factor = UNIT_FACTORS[unit]
        out.add(f"{float(num) * factor:g}{base}")
    return frozenset(out)


def numbers(title: str) -> frozenset[str]:
    """Numbers outside pack sizes (counts, ply, sizes): must match exactly."""
    return frozenset(f"{float(n):g}" for n in re.findall(r"\d+(?:\.\d+)?", SIZE_RE.sub(" ", title.lower())))


def tokens(title: str) -> list[str]:
    t = SIZE_RE.sub(" ", title.lower())
    t = re.sub(r"[^\w\s]", " ", t)
    return [w for w in t.split() if w not in STOPWORDS and not w.isdigit()]


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


# ── db ────────────────────────────────────────────────────────────────────────

def load_products(db: Client) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    start = 0
    while True:
        batch = (
            db.table("products").select("id,vendor_id,barcode,title,in_stock")
            .order("id").range(start, start + 999).execute().data
        )
        rows.extend(batch)
        if len(batch) < 1000:
            return rows
        start += 1000


def link(a: dict[str, Any], b: dict[str, Any], method: str, confidence: float) -> dict[str, Any]:
    lo, hi = sorted([a["id"], b["id"]])
    return {"product_a_id": lo, "product_b_id": hi, "method": method, "confidence": round(confidence, 3)}


# ── matching ──────────────────────────────────────────────────────────────────

def barcode_links(products: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Star-link one product per vendor within each barcode. Returns links and product → group size."""
    groups: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for p in sorted(products, key=lambda p: not p["in_stock"]):
        if p["barcode"]:
            groups[p["barcode"]].setdefault(p["vendor_id"], p)

    links: list[dict[str, Any]] = []
    group_size: dict[str, int] = {}
    for per_vendor in groups.values():
        members = list(per_vendor.values())
        for m in members:
            group_size[m["id"]] = len(members)
        links.extend(link(members[0], m, "barcode", 1.0) for m in members[1:])
    return links, group_size


def title_links(products: list[dict[str, Any]], group_size: dict[str, int]) -> list[dict[str, Any]]:
    """Match each product with no cross-store barcode match to its best title match elsewhere."""
    Key = tuple[frozenset[str], frozenset[str]]
    index: dict[str, list[tuple[dict[str, Any], frozenset[str], Key]]] = defaultdict(list)
    for p in products:
        toks = tokens(p["title"])
        if toks:
            index[toks[0]].append((p, frozenset(toks), (sizes(p["title"]), numbers(p["title"]))))

    links: list[dict[str, Any]] = []
    for p in products:
        if group_size.get(p["id"], 1) > 1:
            continue
        toks = tokens(p["title"])
        p_key = (sizes(p["title"]), numbers(p["title"]))
        # Without a pack size (e.g. loose produce) stores may price per kg vs per piece.
        if not toks or not p_key[0]:
            continue
        p_toks = frozenset(toks)
        best, best_key = None, (0.0, 0)
        for cand, c_toks, c_key in index[toks[0]]:
            if cand["vendor_id"] == p["vendor_id"] or c_key != p_key:
                continue
            score = jaccard(p_toks, c_toks)
            key = (score, group_size.get(cand["id"], 1))
            if score >= TITLE_THRESHOLD and key > best_key:
                best, best_key = cand, key
        if best:
            links.append(link(p, best, "title", best_key[0]))
    return links


def groups_from_links(links: list[dict[str, Any]]) -> dict[str, str]:
    """Union-find over links → {product_id: group_id}, group_id = smallest member id."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for l in links:
        a, b = find(l["product_a_id"]), find(l["product_b_id"])
        if a != b:
            parent[max(a, b)] = min(a, b)
    return {pid: find(pid) for pid in parent}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    products = load_products(db)
    log.info("Loaded %d products", len(products))

    by_barcode, group_size = barcode_links(products)
    by_title = title_links(products, group_size)
    links = list({(l["product_a_id"], l["product_b_id"]): l for l in by_barcode + by_title}.values())
    log.info("Links: %d barcode, %d title, %d unique", len(by_barcode), len(by_title), len(links))

    if args.dry_run:
        names = {p["id"]: p["title"] for p in products}
        for l in [l for l in links if l["method"] == "title"][:25]:
            log.info("  %.2f  %s  ⟷  %s", l["confidence"], names[l["product_a_id"]], names[l["product_b_id"]])
        return 0

    db.table("product_links").delete().neq("method", "").execute()
    for start in range(0, len(links), DB_BATCH):
        db.table("product_links").insert(links[start:start + DB_BATCH]).execute()
    log.info("Wrote %d links", len(links))

    groups = [{"id": pid, "g": gid} for pid, gid in groups_from_links(links).items()]
    for start in range(0, max(len(groups), 1), GROUP_BATCH):
        db.rpc("set_product_groups", {"groups": groups[start:start + GROUP_BATCH], "reset": start == 0}).execute()
    log.info("Assigned %d products to %d groups", len(groups), len({g["g"] for g in groups}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
