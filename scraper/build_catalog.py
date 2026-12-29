"""
Builds everything the website reads, from the raw scraped products:

  1. Parse each product (pack size, unit price) and classify it into an aisle/shelf.
  2. Link the same product across stores: barcode matches first, then strict title
     matches. Groups are merged greedily, strongest evidence first, and a group may
     never hold two products from one store or prices more than ~2x apart.
  3. Build one catalog row per comparable item, plus store comparison stats, and push what
     changed to the website's own database (site_sync.py → Cloudflare D1). Supabase keeps only
     the derived product columns and the daily store index; the site never reads it.

Usage:
    python scraper/build_catalog.py [--dry-run]
"""

import argparse
import hashlib
import json
import logging
import math
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from statistics import mean
from typing import Any

from dotenv import load_dotenv
from postgrest import ReturnMethod
from supabase import Client, create_client

from parse import (
    NOISE, Size, clean_title, jaccard, name_tokens, other_numbers, parse_size,
    sizes_compatible, unit_price,
)
import site_sync
from store_db import fetch_all, split_on_timeout
from taxonomy import AISLES, ShelfModel, classify, fallback_rules

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("catalog")
logging.getLogger("httpx").setLevel(logging.WARNING)

DROP_WINDOW = timedelta(days=7)         # price changes newer than this count as "recent"
MAX_SALE_PCT = 60                       # larger advertised discounts are treated as data errors
LOOSE_MAX_SALE_PCT = 40                 # loose/weighed items: "was" is often per kg, price per portion
NON_FOOD_WEIGHT = 0.6                   # deal scores favour everyday food over toiletries and homeware
NON_FOOD_AISLES = {"household", "beauty", "baby", "pets"}
BARCODE_PRICE_RATIO = 2.2
TITLE_PRICE_RATIO = 1.6
TITLE_MIN_JACCARD = 0.75
ATTR_BATCH = 1000
# A store whose prices we haven't managed to read for this long is left out of the site until a
# scrape succeeds again: week-old prices shown as "cheapest today" mislead shoppers.
HIDE_AFTER = timedelta(days=3)

# Preferred source for display titles/images: stores with clean, consistently cased names.
TITLE_PREFERENCE = ["seoudi", "hyperone", "talabat", "carrefour", "breadfast", "gourmet", "metro", "spinneys", "oscar"]


@dataclass
class Item:
    id: str
    num: int
    vendor: str
    sku: str
    barcode: str | None
    title: str
    brand: str | None
    category: str | None
    subcategory: str | None
    url: str | None
    image_url: str | None
    price: float
    original_price: float
    in_stock: bool
    first_seen_at: str
    last_seen_at: str
    branch_mask: int | None = None   # bit i = in stock at the vendor's branch i (None: no branch data)
    size: Size = field(init=False)
    toks: frozenset[str] = field(init=False)
    nums: frozenset[str] = field(init=False)
    first_word: str = field(init=False)
    aisle: str | None = None
    shelf: str | None = None
    stored_attrs: tuple[Any, ...] | None = None  # what the products row holds now

    def __post_init__(self) -> None:
        self.size = parse_size(self.title)
        self.toks = name_tokens(self.title)
        self.nums = other_numbers(self.title)
        words = re.findall(r"[a-z0-9]+", ascii_lower(self.brand or self.title))
        self.first_word = words[0] if words else ""


def ascii_lower(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", ascii_lower(s)).strip("-")[:80] or "item"


# ── loading ───────────────────────────────────────────────────────────────────

def load_items(db: Client, vendors: dict[str, str]) -> list[Item]:
    rows = fetch_all(
        db, "products",
        "id,num,vendor_id,sku,barcode,title,brand,category,subcategory,url,image_url,"
        "price,original_price,in_stock,first_seen_at,last_seen_at,branch_mask,"
        "aisle,shelf,size_qty,size_unit,pack_count,group_id",
        delisted_at=("is_", "null"),
    )
    items = []
    for r in rows:
        if r["price"] is None:
            continue
        items.append(Item(
            id=r["id"], num=r["num"], vendor=vendors[r["vendor_id"]], sku=r["sku"],
            barcode=r["barcode"], title=r["title"], brand=r["brand"], category=r["category"],
            subcategory=r["subcategory"], url=r["url"], image_url=r["image_url"],
            price=float(r["price"]), original_price=float(r["original_price"] or r["price"]),
            in_stock=r["in_stock"], first_seen_at=r["first_seen_at"], last_seen_at=r["last_seen_at"],
            branch_mask=r.get("branch_mask"),
            stored_attrs=attr_key(r["aisle"], r["shelf"], r["size_qty"], r["size_unit"],
                                  r["pack_count"], r["group_id"]),
        ))
    return items


def attr_key(aisle: str | None, shelf: str | None, qty: Any, unit: str | None, pack: Any,
             group_id: str | None) -> tuple[Any, ...]:
    """Comparable form of the derived columns build_catalog writes back to products."""
    return (aisle, shelf, None if qty is None else round(float(qty), 3), unit, int(pack or 1), group_id)


def load_changes(db: Client) -> dict[str, list[tuple[str, float]]]:
    """product_id → [(scraped_at, price), ...] for the last 90 days, oldest first."""
    since = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    rows = fetch_all(db, "price_history", "id,product_id,price,scraped_at", scraped_at=("gte", since))
    out: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for r in rows:
        out[r["product_id"]].append((r["scraped_at"], float(r["price"])))
    for v in out.values():
        v.sort()
    return out


# ── classification ────────────────────────────────────────────────────────────

def classify_items(items: list[Item]) -> Counter:
    """Rules first; a model trained on the confident rule results fills in the rest."""
    sources: dict[str, str] = {}
    for it in items:
        it.aisle, it.shelf, sources[it.id] = classify(it.category, it.subcategory, it.title)

    def words(it: Item) -> frozenset[str]:
        return it.toks | {f"brand:{it.first_word}"}

    docs = [(words(it), (it.aisle, it.shelf)) for it in items if sources[it.id] == "rule"]
    docs += [(words(it), ShelfModel.EXCLUDED) for it in items if sources[it.id] == "excluded"]
    model = ShelfModel().fit(docs)

    for it in items:
        src = sources[it.id]
        if src == "default":
            label, _ = model.predict(words(it), aisle=it.aisle)
            if label and label != ShelfModel.EXCLUDED:
                it.shelf = label[1]
            else:
                it.aisle = None
        elif src == "unknown":
            label, p = model.predict(words(it))
            if label and p >= (0.7 if label == ShelfModel.EXCLUDED else 0.6):
                if label != ShelfModel.EXCLUDED:
                    it.aisle, it.shelf = label
            elif guess := fallback_rules(it.title):
                it.aisle, it.shelf = guess
    return Counter(sources.values())


# ── linking ───────────────────────────────────────────────────────────────────

def related(a: Item, b: Item) -> bool:
    """Loose sanity check for barcode matches: stores sometimes attach the wrong barcode."""
    return a.first_word == b.first_word or jaccard(a.toks, b.toks) >= 0.25


def barcode_edges(items: list[Item]) -> list[tuple[float, float, Item, Item]]:
    buckets: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        if it.barcode:
            buckets[it.barcode].append(it)
    edges = []
    for group in buckets.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a.vendor == b.vendor or a.nums != b.nums:
                    continue
                if not sizes_compatible(a.size, b.size, strict=False) or not related(a, b):
                    continue
                edges.append((2 + jaccard(a.toks, b.toks), BARCODE_PRICE_RATIO, a, b))
    return edges


def title_edges(items: list[Item]) -> list[tuple[float, float, Item, Item]]:
    buckets: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        if it.first_word and it.size.qty and it.toks:
            buckets[it.first_word].append(it)
    edges = []
    for group in buckets.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a.vendor == b.vendor or a.nums != b.nums:
                    continue
                if a.barcode and b.barcode and a.barcode != b.barcode:
                    continue                       # both barcoded but different → different products
                if not sizes_compatible(a.size, b.size, strict=True):
                    continue
                j = jaccard(a.toks, b.toks)
                if j < TITLE_MIN_JACCARD:
                    continue
                diff = a.toks ^ b.toks
                if j < 0.9 and not diff <= NOISE:
                    continue
                if max(a.price, b.price) / min(a.price, b.price) > TITLE_PRICE_RATIO:
                    continue
                edges.append((j, TITLE_PRICE_RATIO, a, b))
    return edges


# Words that name a variant (flavour, scent, type). Two names that differ by one of these
# are different products, however much else they share.
VARIANT_WORDS = {
    "vanilla", "chocolate", "choco", "cocoa", "strawberry", "raspberry", "blueberry", "berry",
    "cherry", "banana", "mango", "apple", "orange", "lemon", "lime", "peach", "apricot", "pear",
    "pineapple", "grape", "guava", "pomegranate", "coconut", "caramel", "hazelnut", "peanut",
    "almond", "pistachio", "honey", "mint", "spearmint", "cinnamon", "coffee", "tea", "cheese",
    "cheddar", "paprika", "chili", "chilli", "spicy", "hot", "sweet", "sour", "salted", "salt",
    "pepper", "garlic", "onion", "tomato", "ketchup", "bbq", "barbecue", "chicken", "beef", "meat",
    "tuna", "shrimp", "light", "lite", "diet", "zero", "sugar", "free", "low", "fat", "skimmed",
    "full", "whole", "brown", "white", "red", "green", "yellow", "dark", "milk", "cream", "creamy",
    "lavender", "rose", "jasmine", "aloe", "oud", "musk", "baby", "kids", "men", "women", "mini",
    "large", "small", "jumbo", "max", "extra", "double", "triple", "plus", "pro", "night", "day",
}


CONNECTOR = re.compile(r"(?:&|\+|\band\b|\bwith\b|\bw/)\s*([a-z]+)")


def added_ingredients(title: str) -> set[str]:
    """Words right after '&', 'and', 'with' or '+': usually a second flavour or ingredient."""
    return {_stem_word(w) for w in CONNECTOR.findall(ascii_lower(title))}


def _stem_word(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def containment_edges(items: list[Item]) -> list[tuple[float, float, Item, Item]]:
    """
    For products without barcodes (Metro, some Talabat): same brand word, same size, and
    every word of the shorter name appears in the longer one, which adds at most three
    descriptive words ("Heinz Mayonnaise" ⊂ "Heinz Classic Mayonnaise"), none of them a
    flavour or variant.
    """
    buckets: dict[tuple[str, str | None, float], list[Item]] = defaultdict(list)
    for it in items:
        if it.first_word and it.size.qty and "+" not in it.title:
            buckets[(it.first_word, it.size.unit, round(it.size.qty * (it.size.pack or 1), 2))].append(it)
    edges = []
    for group in buckets.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a.vendor == b.vendor or a.nums != b.nums or (a.barcode and b.barcode):
                    continue
                if not sizes_compatible(a.size, b.size, strict=True):
                    continue
                short, long = sorted((a.toks - NOISE, b.toks - NOISE), key=len)
                extra = long - short
                if len(short) < 2 or not short <= long or len(extra) > 3 or extra & VARIANT_WORDS:
                    continue
                longer = a if len(a.toks - NOISE) >= len(b.toks - NOISE) else b
                if extra & added_ingredients(longer.title):
                    continue                       # "Chocolate & Cranberry" is not "Chocolate"
                if max(a.price, b.price) / min(a.price, b.price) > TITLE_PRICE_RATIO:
                    continue
                # Below strict title matches, so those merge first.
                edges.append((0.5 + 0.2 * jaccard(a.toks, b.toks), TITLE_PRICE_RATIO, a, b))
    return edges


class Groups:
    """Union-find where each group holds at most one product per store."""

    def __init__(self, items: list[Item]) -> None:
        self.parent = {it.id: it.id for it in items}
        self.members: dict[str, list[Item]] = {it.id: [it] for it in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def try_merge(self, a: Item, b: Item, max_ratio: float) -> bool:
        ra, rb = self.find(a.id), self.find(b.id)
        if ra == rb:
            return False
        ma, mb = self.members[ra], self.members[rb]
        if {m.vendor for m in ma} & {m.vendor for m in mb}:
            return False
        prices = [m.price for m in ma + mb]
        if max(prices) / min(prices) > max_ratio:
            return False
        if any(not sizes_compatible(x.size, y.size, strict=False) for x in ma for y in mb):
            return False
        self.parent[rb] = ra
        self.members[ra] = ma + mb
        del self.members[rb]
        return True

    def all(self) -> list[list[Item]]:
        return list(self.members.values())


def link(items: list[Item]) -> list[list[Item]]:
    edges = barcode_edges(items)
    n_barcode = len(edges)
    edges += title_edges(items)
    n_title = len(edges) - n_barcode
    edges += containment_edges(items)
    edges.sort(key=lambda e: -e[0])
    groups = Groups(items)
    accepted = Counter()
    for score, ratio, a, b in edges:
        if groups.try_merge(a, b, ratio):
            accepted["barcode" if score >= 2 else "title" if score >= TITLE_MIN_JACCARD else "name"] += 1
    log.info("Edges: %d barcode, %d title, %d name-containment candidates → merged %d by barcode, "
             "%d by title, %d by name", n_barcode, n_title, len(edges) - n_barcode - n_title,
             accepted["barcode"], accepted["title"], accepted["name"])
    return groups.all()


# ── catalog rows ──────────────────────────────────────────────────────────────

def last_change(history: list[tuple[str, float]]) -> tuple[float | None, str | None]:
    """(previous price, time of the latest change) — None if the price never changed."""
    if len(history) < 2:
        return None, None
    return history[-2][1], history[-1][0]


def offer(it: Item, history: list[tuple[str, float]]) -> dict[str, Any]:
    prev, changed_at = last_change(history)
    up, unit = unit_price(it.price, it.size)
    o = {
        "vendor": it.vendor, "price": it.price, "original_price": it.original_price,
        "in_stock": it.in_stock, "url": it.url, "num": it.num, "product_id": it.id,
        "title": it.title, "size": it.size.label(), "unit_price": up, "unit": unit,
        "prev_price": prev, "changed_at": changed_at,
    }
    if it.branch_mask is not None:
        o["branches"] = it.branch_mask   # the site matches it against the shopper's neighbourhood
    return o


def best_by_preference(members: list[Item], attr: str) -> Any:
    ranked = sorted(members, key=lambda m: TITLE_PREFERENCE.index(m.vendor))
    return next((getattr(m, attr) for m in ranked if getattr(m, attr)), None)


def deal_score(pct: float, egp: float, weight: float) -> float:
    """Percent saved, scaled by (capped) money saved: 20% off 60 EGP beats 40% off 2 EGP."""
    return pct * math.log1p(min(egp, 100)) * weight


def catalog_row(members: list[Item], changes: dict[str, list[tuple[str, float]]], now: datetime,
                built_at: str, hidden: Collection[str] = ()) -> dict[str, Any] | None:
    """One comparable item. Offers from hidden stores are left out, but those products still count
    towards the item's identity (key, number, title), so its URL survives a store coming and going."""
    aisle_votes = Counter((m.aisle, m.shelf) for m in members if m.aisle)
    if not aisle_votes:
        return None
    aisle, shelf = aisle_votes.most_common(1)[0][0]

    offers = sorted((offer(m, changes.get(m.id, [])) for m in members if m.vendor not in hidden),
                    key=lambda o: (not o["in_stock"], o["price"]))
    live = [o for o in offers if o["in_stock"]]
    if not live:
        return None
    best, worst = live[0], live[-1]
    anchor = min(members, key=lambda m: m.num)
    title = clean_title(best_by_preference(members, "title"))
    size = next((m.size for m in members if m.size.label()), members[0].size)

    sale_pct, sale_vendor, sale_egp = 0.0, None, 0.0
    for o in live:
        if o["original_price"] > o["price"]:
            pct = (1 - o["price"] / o["original_price"]) * 100
            cap = MAX_SALE_PCT if o["size"] else LOOSE_MAX_SALE_PCT
            if pct <= cap and pct > sale_pct:
                sale_pct, sale_vendor = pct, o["vendor"]
                sale_egp = o["original_price"] - o["price"]

    drop = (0.0, None, None, None)
    rise = (0.0, None)
    for o in live:
        if o["prev_price"] is None or o["changed_at"] is None:
            continue
        if now - datetime.fromisoformat(o["changed_at"]) > DROP_WINDOW:
            continue
        pct = (o["price"] / o["prev_price"] - 1) * 100
        if pct < -drop[0] and pct > -MAX_SALE_PCT:
            drop = (-pct, o["prev_price"] - o["price"], o["vendor"], o["changed_at"])
        elif pct > rise[0]:
            rise = (pct, o["changed_at"])

    saving = worst["price"] - best["price"]
    saving_pct = saving / worst["price"] * 100 if worst["price"] else 0
    weight = NON_FOOD_WEIGHT if aisle in NON_FOOD_AISLES else 1.0
    gap_ok = len(live) > 1 and 5 <= saving_pct <= 60 and saving >= 2
    return {
        "key": anchor.id,
        "num": anchor.num,
        "slug": slugify(title),
        "title": title,
        "brand": best_by_preference(members, "brand"),
        "image_url": best_by_preference(members, "image_url"),
        "aisle": aisle,
        "shelf": shelf,
        "size_label": size.label(),
        "vendors": [o["vendor"] for o in live],
        "n_stores": len(live),
        "best_price": best["price"],
        "best_vendor": best["vendor"],
        "max_price": worst["price"],
        "saving": round(saving, 2),
        "saving_pct": round(saving_pct, 1),
        "unit_price": best["unit_price"],
        "unit": best["unit"],
        "sale_pct": round(sale_pct, 1),
        "sale_vendor": sale_vendor,
        "drop_pct": round(drop[0], 1),
        "drop_amount": round(drop[1], 2) if drop[1] else None,
        "drop_vendor": drop[2],
        "drop_at": drop[3],
        "rise_pct": round(rise[0], 1),
        "rise_at": rise[1],
        "offers": offers,
        "gap_score": round(deal_score(saving_pct, saving, weight), 2) if gap_ok else 0,
        "sale_score": round(deal_score(sale_pct, sale_egp, weight), 2) if sale_pct >= 10 else 0,
        "drop_score": round(deal_score(drop[0], drop[1] or 0, weight), 2) if drop[0] > 0 else 0,
        "first_seen_at": min(m.first_seen_at for m in members),
        "built_at": built_at,
    }


# ── store statistics ──────────────────────────────────────────────────────────

def store_stats(rows: list[dict[str, Any]], vendors: list[str]) -> dict[str, Any]:
    """How each store prices items it shares with other stores, overall and per aisle."""
    premium: dict[tuple[str, str], list[float]] = defaultdict(list)
    cheapest: Counter = Counter()
    versus: dict[tuple[str, str], list[float]] = defaultdict(list)
    counts: Counter = Counter()

    for r in rows:
        for v in r["vendors"]:
            counts[v] += 1
        if r["n_stores"] < 2:
            continue
        prices = {o["vendor"]: o["price"] for o in r["offers"] if o["in_stock"]}
        low = min(prices.values())
        for v, p in prices.items():
            pct = (p / low - 1) * 100
            premium[(v, "all")].append(pct)
            premium[(v, r["aisle"])].append(pct)
            if p <= low + 0.001:
                cheapest[(v, "all")] += 1
                cheapest[(v, r["aisle"])] += 1
        for a in prices:
            for b in prices:
                if a != b:
                    versus[(a, b)].append(prices[a] / prices[b] - 1)

    stats: dict[str, Any] = {}
    for v in vendors:
        aisles = {}
        for (vv, aisle), vals in premium.items():
            if vv == v and aisle != "all" and len(vals) >= 20:
                aisles[aisle] = {
                    "premium": round(mean(vals), 1),
                    "cheapest_share": round(cheapest[(v, aisle)] / len(vals) * 100, 1),
                    "n": len(vals),
                }
        shared = premium.get((v, "all"), [])
        stats[v] = {
            "products": counts[v],
            "shared": len(shared),
            "premium": round(mean(shared), 1) if shared else None,
            "cheapest_share": round(cheapest[(v, "all")] / len(shared) * 100, 1) if shared else None,
            "aisles": aisles,
            "versus": {
                b: {
                    "n": len(vals),
                    "cheaper_share": round(sum(1 for x in vals if x < -0.001) / len(vals) * 100, 1),
                    "avg_diff": round(mean(vals) * 100, 1),
                }
                for (a, b), vals in versus.items() if a == v and len(vals) >= 20
            },
        }
    return stats


def store_freshness(db: Client, vendors: dict[str, str]) -> dict[str, str]:
    """store slug → when its last successful scrape finished (for the site's health check)."""
    rows = (
        db.table("scrape_runs").select("vendor_id,finished_at").eq("status", "done")
        .order("finished_at", desc=True).limit(500).execute().data
    )
    out: dict[str, str] = {}
    for r in rows:
        v = vendors.get(r["vendor_id"])
        if v and v not in out:
            out[v] = r["finished_at"]
    return out


def stale_stores(freshness: dict[str, str], vendors: Iterable[str], now: datetime) -> dict[str, str | None]:
    """Stores to hide → when their prices were last read (None: not in any recent run)."""
    vendors = set(vendors)
    hidden = {
        v: freshness.get(v) for v in sorted(vendors)
        if v not in freshness or now - datetime.fromisoformat(freshness[v]) > HIDE_AFTER
    }
    if len(hidden) == len(vendors):
        # Everything is stale (scraping is down altogether): old prices, dated as such on the
        # home page, beat an empty site. The health check raises the alarm.
        log.error("No store has been scraped in the last %d days; hiding none", HIDE_AFTER.days)
        return {}
    return hidden


# ── main ──────────────────────────────────────────────────────────────────────

def load_coverage(db: Client, vendors: dict[str, str]) -> tuple[dict[int, dict[str, int]], set[str]]:
    """neighbourhood id → {vendor: mask of the branches delivering there}, and the vendors with
    branch coverage at all (a vendor without any delivers wherever it has stock, as far as we know)."""
    ids = {n["slug"]: n["id"] for n in db.table("neighbourhoods").select("slug,id").execute().data if n["id"] is not None}
    coverage: dict[int, dict[str, int]] = {i: {} for i in ids.values()}
    tracked: set[str] = set()
    for c in fetch_all(db, "coverage", "neighbourhood,vendor_id,branch_mask", key="neighbourhood"):
        if c["neighbourhood"] in ids:
            v = vendors[c["vendor_id"]]
            coverage[ids[c["neighbourhood"]]][v] = int(c["branch_mask"])
            tracked.add(v)
    return coverage, tracked


def neighbourhood_reach(offers: list[dict[str, Any]], coverage: dict[int, dict[str, int]],
                        tracked: set[str]) -> tuple[list[int] | None, list[int] | None]:
    """Neighbourhood ids where at least one / at least two stores can deliver the item."""
    if not coverage:
        return None, None
    live = [o for o in offers if o["in_stock"]]
    any_, multi = [], []
    for nb, cov in coverage.items():
        n = 0
        for o in live:
            v = o["vendor"]
            if v not in tracked:
                n += 1
            elif v in cov and (o.get("branches") is None or o["branches"] & cov[v]):
                n += 1
        if n >= 1:
            any_.append(nb)
        if n >= 2:
            multi.append(nb)
    return sorted(any_), sorted(multi)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    vendor_rows = db.table("vendors").select("id,slug").execute().data
    vendors = {v["id"]: v["slug"] for v in vendor_rows}

    items = load_items(db, vendors)
    changes = load_changes(db)
    log.info("Loaded %d listed products, %d with price history", len(items), len(changes))

    sources = classify_items(items)
    log.info("Classified %d / %d into aisles (rule sources: %s)",
             sum(1 for i in items if i.aisle), len(items), dict(sources))

    groups = link(items)
    now = datetime.now(timezone.utc)
    built_at = now.isoformat()
    freshness = store_freshness(db, vendors)
    hidden = stale_stores(freshness, vendors.values(), now)
    if hidden:
        log.warning("Hidden until they can be scraped again: %s",
                    ", ".join(f"{v} (last read {at or 'long ago'})" for v, at in hidden.items()))
    rows = [r for g in groups if (r := catalog_row(g, changes, now, built_at, hidden))]
    multi = sum(1 for r in rows if r["n_stores"] > 1)
    log.info("Catalog: %d items, %d at 2+ stores", len(rows), multi)

    coverage, tracked = load_coverage(db, vendors)
    for r in rows:
        r["nb_any"], r["nb_multi"] = neighbourhood_reach(r["offers"], coverage, tracked)
    log.info("Neighbourhoods: %d, stores with branch coverage: %s", len(coverage), ", ".join(sorted(tracked)) or "none")

    stats = store_stats(rows, sorted(set(vendors.values())))
    aisle_counts: dict[str, Any] = defaultdict(lambda: {"total": 0, "compare": 0, "shelves": Counter()})
    for r in rows:
        a = aisle_counts[r["aisle"]]
        a["total"] += 1
        a["compare"] += r["n_stores"] > 1
        a["shelves"][r["shelf"]] += 1
    overview = {
        "items": len(rows),
        "compare": multi,
        "offers": sum(r["n_stores"] for r in rows),
        "on_sale": sum(1 for r in rows if r["sale_pct"] >= 10),
        "drops": sum(1 for r in rows if r["drop_pct"] > 0),
        "rises": sum(1 for r in rows if r["rise_pct"] > 0),
        "checked_at": max(freshness.values(), default=built_at),
        "built_at": built_at,
        "hidden": hidden,
        "taxonomy": [
            {
                "slug": slug, "label": label,
                "total": aisle_counts[slug]["total"], "compare": aisle_counts[slug]["compare"],
                "shelves": [
                    {"slug": s, "label": sl, "count": aisle_counts[slug]["shelves"][s]}
                    for s, sl in shelves if aisle_counts[slug]["shelves"][s]
                ],
            }
            for slug, label, shelves in AISLES if aisle_counts[slug]["total"]
        ],
    }

    if args.dry_run:
        for v, s in stats.items():
            log.info("%-9s products=%-6s shared=%-5s premium=%s%% cheapest=%s%%",
                     v, s["products"], s["shared"], s["premium"], s["cheapest_share"])
        return 0

    group_of = {m.id: min(g, key=lambda x: x.num).id for g in groups for m in g}
    # The website's copy (Cloudflare D1): only rows whose content changed are sent.
    for r in rows:
        content = {k: v for k, v in r.items() if k != "built_at"}
        r["content_hash"] = hashlib.sha1(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()
    listed = {r["key"] for r in rows}
    product_groups = {m.num: group_of[m.id] for g in groups for m in g if group_of[m.id] in listed}
    synced = True
    if site := site_sync.connect():
        try:
            site_sync.push(site, db, vendors, rows, product_groups, {
                "overview": overview,
                "stores": stats,
                "freshness": {"synced_at": datetime.now(timezone.utc).isoformat(), "stores": freshness},
            })
        except Exception:
            # Keep going: the next run's diff repairs a half-finished push.
            log.exception("Pushing to the website failed; it keeps showing the previous data")
            synced = False

    # Only products whose aisle, size or group changed: an UPDATE rewrites the row even
    # when nothing differs, and 65k of those a run eats the free tier's disk budget.
    attrs = [
        {"id": it.id, "aisle": it.aisle, "shelf": it.shelf, "size_qty": it.size.qty,
         "size_unit": it.size.unit, "pack_count": it.size.pack, "group_id": group_of[it.id]}
        for it in items
        if it.stored_attrs != attr_key(it.aisle, it.shelf, it.size.qty, it.size.unit,
                                       it.size.pack, group_of[it.id])
    ]
    for start in range(0, len(attrs), ATTR_BATCH):
        split_on_timeout(
            lambda batch: [db.rpc("set_product_attrs", {"rows": batch}).execute()],
            attrs[start:start + ATTR_BATCH],
        )
    log.info("Updated attributes for %d of %d products", len(attrs), len(items))

    today = now.date().isoformat()
    index_rows = []
    for v, s in stats.items():
        if s["premium"] is not None:
            index_rows.append({"day": today, "vendor": v, "aisle": "all", "premium": s["premium"],
                               "cheapest_share": s["cheapest_share"], "n": s["shared"]})
        for aisle, a in s["aisles"].items():
            index_rows.append({"day": today, "vendor": v, "aisle": aisle, "premium": a["premium"],
                               "cheapest_share": a["cheapest_share"], "n": a["n"]})
    if index_rows:
        db.table("store_index").upsert(index_rows, on_conflict="day,vendor,aisle",
                                       returning=ReturnMethod.minimal).execute()
    log.info("Wrote stats for %d stores", len(stats))
    return 0 if synced else 1


if __name__ == "__main__":
    sys.exit(main())
