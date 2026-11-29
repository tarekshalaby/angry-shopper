"""Parse pack sizes, counts and name tokens out of product titles."""

import re
from dataclasses import dataclass

UNITS: dict[str, tuple[str, float]] = {
    "kg": ("g", 1000), "kgs": ("g", 1000), "kilo": ("g", 1000), "k": ("g", 1000),
    "g": ("g", 1), "gm": ("g", 1), "gms": ("g", 1), "gr": ("g", 1), "grm": ("g", 1),
    "gram": ("g", 1), "grams": ("g", 1),
    "l": ("ml", 1000), "lt": ("ml", 1000), "ltr": ("ml", 1000), "liter": ("ml", 1000),
    "liters": ("ml", 1000), "litre": ("ml", 1000), "litres": ("ml", 1000),
    "ml": ("ml", 1), "cl": ("ml", 10),
}
UNIT_ALT = "kgs|kg|kilo|grams|gram|grm|gms|gm|gr|g|litres|litre|liters|liter|ltr|lt|ml|cl|l|k"
NUM = r"\d+(?:[.,]\d+)?"

# "6 x 200ml" / "200ml x 6"
MULTI_BEFORE = re.compile(rf"\b(\d+)\s*[x×*]\s*({NUM})\s*({UNIT_ALT})\b")
MULTI_AFTER = re.compile(rf"\b({NUM})\s*({UNIT_ALT})\s*[x×*]\s*(\d+)\b")
# "200 g", "1.5L", "53-63g" (range → first value)
SIZE = re.compile(rf"(?<![\d.])({NUM})(?:\s*-\s*{NUM})?\s*({UNIT_ALT})\b")
PACK = re.compile(
    r"\b(?:pack of|set of|box of|bundle of)\s*(\d+)(?:\s*\+\s*(\d+))?"
    r"|\b(\d+)\s*(?:\+\s*(\d+)\s*)?(?:pack|pk|packs)\b"
    r"|\b(\d+)\s*\+\s*(\d+)\s*free\b"
)
# Seoudi-style "1 Liter - 2 Pieces": a count after the size, set off by a dash or comma, is a pack.
TRAILING_PACK = re.compile(r"[-,]\s*(\d+)\s*(?:pieces|piece|pcs|pc|cans|bottles)\b")
PIECES = re.compile(
    r"(?<!size )\b(\d+)\s*(?:pcs|pc|pieces|piece|rolls|roll|sheets|bags|teabags|sachets|sticks|capsules|"
    r"caps|tablets|tabs|diapers|wipes|count|ct|cans|bottles|eggs|units)\b"
)

STOPWORDS = {
    "the", "and", "with", "of", "for", "in", "a", "an", "by", "from", "&",
    "discount", "offer", "promo", "new",
}
# Words that don't change what a product is, so they may differ between two stores' titles.
NOISE = {
    "original", "classic", "regular", "plain", "natural", "fresh", "pure", "bottle", "can",
    "jar", "pouch", "box", "bag", "tin", "plastic", "glass", "pack", "packet", "piece",
    "pieces", "pcs", "flavour", "flavor", "flavored", "flavoured", "size", "value", "family",
    "black", "egypt", "egyptian", "premium", "drink", "tub", "cup", "pot", "carton", "sachet",
}


@dataclass(frozen=True)
class Size:
    qty: float | None        # per single item, in g / ml / pieces
    unit: str | None         # 'g' | 'ml' | 'pc'
    pack: int                # number of items in the pack

    @property
    def total(self) -> float | None:
        return self.qty * self.pack if self.qty else None

    def label(self) -> str | None:
        if not self.qty or not self.unit:
            return f"{self.pack} pack" if self.pack > 1 else None
        q, u = self.qty, self.unit
        if u == "g" and q >= 1000:
            q, u = q / 1000, "kg"
        elif u == "ml" and q >= 1000:
            q, u = q / 1000, "L"
        elif u == "pc":
            u = "pcs" if q > 1 else "pc"
        amount = f"{q:g} {u}"
        return f"{self.pack} × {amount}" if self.pack > 1 else amount


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def parse_size(title: str) -> Size:
    t = title.lower().replace("×", "x")
    pack = 1

    m = MULTI_BEFORE.search(t)
    if m:
        unit, factor = UNITS[m.group(3)]
        return Size(_num(m.group(2)) * factor, unit, int(m.group(1)))
    m = MULTI_AFTER.search(t)
    if m:
        unit, factor = UNITS[m.group(2)]
        return Size(_num(m.group(1)) * factor, unit, int(m.group(3)))

    m = PACK.search(t)
    if m:
        a, b, c, d, e, f = m.groups()
        if a:
            pack = int(a) + int(b or 0)
        elif c:
            pack = int(c) + int(d or 0)
        else:
            pack = int(e) + int(f)
        pack = pack if 1 < pack <= 200 else 1

    sizes = [(UNITS[m.group(2)][0], _num(m.group(1)) * UNITS[m.group(2)][1], m.end()) for m in SIZE.finditer(t)]
    sizes = [s for s in sizes if s[1] > 0]
    if sizes:
        unit, qty, end = sizes[0]
        if unit == "g" and qty < 1:        # "0.5 g" style noise
            return Size(None, None, pack)
        if pack == 1 and (m := TRAILING_PACK.search(t, end)) and 1 < int(m.group(1)) <= 48:
            pack = int(m.group(1))
        return Size(qty, unit, pack)

    counts = [int(n) for n in PIECES.findall(t)]
    if counts and pack == 1:
        n = max(counts)
        if 1 < n <= 1000:
            return Size(float(n), "pc", 1)
    return Size(None, None, pack)


def unit_price(price: float, size: Size) -> tuple[float | None, str | None]:
    """Price per kg, per L, or per piece."""
    total = size.total
    if not total or not size.unit:
        return None, None
    if size.unit == "g":
        return round(price / total * 1000, 2), "kg"
    if size.unit == "ml":
        return round(price / total * 1000, 2), "L"
    return round(price / total, 2), "pc"


def sizes_compatible(a: Size, b: Size, *, strict: bool) -> bool:
    """
    Same pack count and roughly the same size. `strict` (name-only matches) requires both
    sizes known and within 4%: 45 g and 50 g jars are different products. Barcode matches
    allow 12%, since stores round or misstate sizes of the same item.
    """
    if a.pack != b.pack:
        return False
    if not a.qty or not b.qty:
        return not strict
    if (a.unit == "pc") != (b.unit == "pc"):
        return False
    if a.unit == b.unit:
        tolerance = 1.04 if strict else 1.12
    else:
        tolerance = 1.25                                # g vs ml for creams, yoghurts...
    return max(a.qty, b.qty) / min(a.qty, b.qty) <= tolerance


def _stem(w: str) -> str:
    w = w.replace("'", "")
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def name_tokens(title: str) -> frozenset[str]:
    t = title.lower().replace("’", "'")
    t = MULTI_BEFORE.sub(" ", t)
    t = MULTI_AFTER.sub(" ", t)
    t = SIZE.sub(" ", t)
    t = PACK.sub(" ", t)
    t = PIECES.sub(" ", t)
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return frozenset(
        _stem(w) for w in t.split()
        if w not in STOPWORDS and not w.isdigit() and len(w) > 1
    )


def other_numbers(title: str) -> frozenset[str]:
    """Numbers outside sizes/packs (shade numbers, ply, model numbers) — must match exactly."""
    t = title.lower()
    for rx in (MULTI_BEFORE, MULTI_AFTER, SIZE, PACK, PIECES):
        t = rx.sub(" ", t)
    return frozenset(f"{float(n):g}" for n in re.findall(r"\d+(?:\.\d+)?", t))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def clean_title(title: str) -> str:
    t = re.sub(r"\s*[-–]?\s*discount\s*%?\s*$", "", title, flags=re.I)
    t = re.sub(r"^\s*-\s*", "", t)
    t = re.sub(r"\s+", " ", t).strip(" -,")
    if t.isupper() or sum(c.isupper() for c in t) > 0.7 * sum(c.isalpha() for c in t):
        t = re.sub(r"[A-Za-z][A-Za-z']*", lambda m: m.group(0).capitalize(), t.lower())
        t = re.sub(r"(\d)\s?(Ml|Kg|G|Gm|Ltr)\b", lambda m: m.group(1) + m.group(2).lower(), t)
        t = re.sub(r"(\d)\s?[lL]\b", r"\1L", t)
    return t
