"""
Branch coverage — which branch of each store delivers to each neighbourhood.

Most stores stock (and some price) per branch, and pick the branch from the delivery address.
This asks each store's own "who serves this point?" lookup for a few points in every
neighbourhood in data/neighbourhoods.json, and writes:

    neighbourhoods  the list shoppers pick from
    branches        every branch that serves at least one neighbourhood, with a fixed bit (0–52)
    coverage        neighbourhood × store → bitmask of the branches that deliver there

Scrapers then record, per product, a bitmask of the branches that have it in stock
(products.branch_mask), and the site shows a product in a neighbourhood when the two overlap.

Lookups:
    Seoudi, Hyper One   GraphQL findStore(lat, lng) → district → available_store.storeSource.source_code,
    and Spinneys        and their own list of cities and districts for the places in LISTED
    Metro               POST /select-my-branch2 (lat, long) → branches (the shopper picks one; we keep all)
    Gourmet             delivery zones from /ge_location/location/boundarycollection/ (polygons), matched
                        locally; then /ge_location/location/switch/ once per zone → the zone's inventory
                        source (the context_ge_msi_source_code cookie it sets)
    Oscar               delivery zones from GetRegions (polygons), matched locally

Coverage changes rarely, so this runs weekly (and on demand), not with every scrape.

Usage:
    python scraper/branches.py [--dry-run] [--stores seoudi,spinneys,...]
"""

import argparse
import asyncio
import json
import logging
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote_plus

import httpx
from dotenv import load_dotenv
from supabase import create_client

import robots
from bot import USER_AGENT
from oscar import APP_KEY as OSCAR_APP_KEY, BASE as OSCAR_BASE

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-8s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("branches")
logging.getLogger("httpx").setLevel(logging.WARNING)

NEIGHBOURHOODS = Path(__file__).parent / "data" / "neighbourhoods.json"
HEADERS = {"User-Agent": USER_AGENT}
REQUEST_DELAY = 1.5
MAX_BIT = 52            # masks travel through JSON to the site; keep them exact as JS numbers
OFFSET_M = 700          # extra sample points this far N/S/E/W of a neighbourhood's centre

Point = tuple[float, float]
Place = Point | str       # a point on the map, or a name in the store's own list
Branch = tuple[str, str]  # (code, name)


def sample_points(lat: float, lon: float) -> list[Point]:
    """The centre plus four points around it, so a zone edge near the centre doesn't hide a branch."""
    dlat = OFFSET_M / 111_320
    dlon = OFFSET_M / (111_320 * math.cos(math.radians(lat)))
    return [(lat, lon), (lat + dlat, lon), (lat - dlat, lon), (lat, lon + dlon), (lat, lon - dlon)]


class Client:
    def __init__(self) -> None:
        self.http = httpx.Client(headers=HEADERS, timeout=60, follow_redirects=True)
        self.last: dict[str, float] = {}

    def wait(self, host: str) -> None:
        gap = time.monotonic() - self.last.get(host, 0)
        if gap < REQUEST_DELAY:
            time.sleep(REQUEST_DELAY - gap)
        self.last[host] = time.monotonic()

    def post(self, url: str, **kw: Any) -> httpx.Response:
        self.wait(httpx.URL(url).host)
        for attempt in range(3):
            try:
                r = self.http.post(url, **kw)
                r.raise_for_status()
                return r
            except httpx.HTTPError as e:
                if attempt == 2:
                    raise
                log.warning("%s failed (%s), retrying", url, e)
                time.sleep(5 * (attempt + 1))
        raise AssertionError("unreachable")


# ── per-store lookups: point → branches serving it ───────────────────────────

MAGENTO = {
    "seoudi": "https://mcprod.seoudisupermarket.com/graphql",
    "hyperone": "https://mcprod.hyperone.com.eg/graphql",
    "spinneys": "https://mcprod.spinneys-egypt.com/graphql",
}
# These shops' maps have holes (Spinneys' names no branch for Downtown), and in a large town our five points miss
# branches. So these places are also looked up in the shop's own list, under the name it gives a city or a district.
LISTED = {
    "spinneys": {
        "mohandeseen": "Mohandeseen", "agouza": "Agouza", "imbaba": "Corniche Imbaba", "manial": "Al Manial",
        "faisal": "Faisal District Haram", "sheikh-zayed": "Sheikh Zayed", "6th-of-october": "6th of October",
        "hadayek-october": "Hadayek October - Elmokhabarat District", "downtown": "DownTown",
        "garden-city": "Garden City", "abdeen": "Abdin", "sayeda-zeinab": "Al Monira",
        "old-cairo": "New Fostat City", "shubra": "Shoubra", "abbasiya": "Nasr City 2", "sheraton": "Sheraton",
        "nozha": "El Nozha", "first-settlement": "New Cairo 1st Settlement",
        "third-settlement": "New Cairo 3rd Settlement", "fifth-settlement": "New Cairo 5th Settlement",
        "mostakbal-city": "Elmostakbal City",
    },
    "seoudi": {
        "6th-of-october": "October", "hadayek-october": "Hadayek October", "zaytoun": "Al Zaytoun",
        "nasr-city": "Nasr City", "new-maadi": "New Maadi", "first-settlement": "First Settlement",
        "fifth-settlement": "Fifth Settlement",
    },
    "hyperone": {"faisal": "Faisal", "zaytoun": "Helmeyat Alzaytoun", "hadayek-el-kobba": "Hadayek El-Kobba"},
}


class Magento:
    BRANCH = "available_store { name is_active storeSource { source_code } }"
    MAP = f"query($lat:String!,$lng:String!){{ findStore(lat:$lat,lng:$lng){{ district {{ {BRANCH} }} }} }}"
    LIST = ('{ country(id:"EG"){ available_regions { available_cities { name '
            f"available_districts {{ name is_active {BRANCH} }} }} }} }} }}")

    def __init__(self, store: str) -> None:
        self.url = MAGENTO[store]
        self.listed: dict[str, list[Branch]] = {}

    def ask(self, c: Client, query: str, **variables: str) -> dict[str, Any]:
        body = c.post(self.url, json={"query": query, "variables": variables}).json()
        if body.get("errors"):
            raise RuntimeError(f"{self.url} answered {body['errors']}")
        return body["data"]

    @staticmethod
    def branch(district: dict[str, Any] | None) -> list[Branch]:
        s = (district or {}).get("available_store") or {}
        code = (s.get("storeSource") or {}).get("source_code")
        return [(str(code).strip(), (s.get("name") or "").strip())] if code and s.get("is_active", True) else []

    def __call__(self, c: Client, place: Place) -> list[Branch]:
        if isinstance(place, str):
            return self.in_list(c, place)
        found = self.ask(c, self.MAP, lat=str(place[0]), lng=str(place[1]))["findStore"] or {}
        return self.branch(found.get("district"))

    def in_list(self, c: Client, name: str) -> list[Branch]:
        """The branches of a city or a district, without those that serve under a tenth of the city."""
        if not self.listed:
            self.listed = defaultdict(list)
            for region in self.ask(c, self.LIST)["country"]["available_regions"]:
                for city in region["available_cities"] or []:
                    for district in city["available_districts"] or []:
                        if district["is_active"]:
                            for known_as in {city["name"].strip(), district["name"].strip()}:
                                self.listed[known_as] += self.branch(district)
        found = self.listed[name]
        if not found:
            raise RuntimeError(f"the list of districts names no branch for {name!r} any more")
        count = Counter(code for code, _ in found)
        return [(code, label) for code, label in dict(found).items() if count[code] * 10 >= len(found)]


class Metro:
    BASE = "https://www.metro-markets.com"

    def __init__(self) -> None:
        self.token: str | None = None

    def __call__(self, c: Client, p: Point) -> list[Branch]:
        if not self.token:
            c.wait("www.metro-markets.com")
            page = c.http.get(f"{self.BASE}/select-my-branch").text
            m = re.search(r'name="_token" value="([^"]+)"', page)
            if not m:
                raise RuntimeError("Metro branch page has no form token")
            self.token = m.group(1)
        body = c.post(f"{self.BASE}/select-my-branch2",
                      data={"_token": self.token, "latitude": str(p[0]), "longitude": str(p[1])}).json()
        found = (body.get("branches") or {}).get("branches") or []
        return [(str(b["id"]), (b.get("name") or "").strip()) for b in found]


class Oscar:
    URL = f"{OSCAR_BASE}/GetRegions/{OSCAR_APP_KEY}"

    def __init__(self) -> None:
        self.zones: list[tuple[str, str, list[list[float]]]] | None = None

    def __call__(self, c: Client, p: Point) -> list[Branch]:
        if self.zones is None:
            regions = c.post(self.URL).json().get("regions") or []
            self.zones = [(r["Code"], r.get("Name") or r["Code"], json.loads(r["Boundries"]))
                          for r in regions if r.get("Boundries")]
        return [(code, name) for code, name, poly in self.zones if inside(p, poly)]


class Gourmet:
    """Gourmet's site picks a delivery zone from the shopper's pin, and the zone's inventory source
    (a cookie) decides what shows as in stock. Guests can ask, given any form_key sent both as a
    field and as a cookie."""
    BASE = "https://gourmetegypt.com/ge_location/location"
    FORM_KEY = "angryshopper0001"

    def __init__(self) -> None:
        self.zones: list[tuple[str, list[list[float]]]] | None = None
        self.sources: dict[str, Branch | None] = {}     # zone id → its source (None: no delivery)

    def form(self, c: Client, path: str, data: dict[str, str]) -> httpx.Response:
        c.wait("gourmetegypt.com")
        r = c.http.post(f"{self.BASE}/{path}/", data={**data, "form_key": self.FORM_KEY},
                        cookies={"form_key": self.FORM_KEY}, follow_redirects=False)
        if r.status_code >= 400:
            r.raise_for_status()
        return r

    def __call__(self, c: Client, p: Point) -> list[Branch]:
        if self.zones is None:
            body = self.form(c, "boundarycollection", {}).json()
            if isinstance(body, str):       # the JSON comes wrapped in a JSON string
                body = json.loads(body)
            self.zones = [(zid, [[float(lat), float(lon)] for lat, lon in poly])
                          for zid, poly in (body.get("coordinates") or {}).items() if poly]
            if not self.zones:
                raise RuntimeError("Gourmet returned no delivery zones")
        zone = next((zid for zid, poly in self.zones if inside(p, poly)), None)
        if zone is None:
            return []
        if zone not in self.sources:
            r = self.form(c, "switch", {"latitude": str(p[0]), "longitude": str(p[1])})
            code = r.cookies.get("context_ge_msi_source_code")
            name = unquote_plus(r.cookies.get("context_ge_msi_source_name") or "")
            self.sources[zone] = (code, name or code) if code and code != "deleted" else None
        found = self.sources[zone]
        return [found] if found else []


def inside(p: Point, poly: list[list[float]]) -> bool:
    """Ray casting; poly is [[lat, lon], …]."""
    lat, lon = p
    hit, j = False, len(poly) - 1
    for i in range(len(poly)):
        yi, xi = poly[i]
        yj, xj = poly[j]
        if (xi > lon) != (xj > lon) and lat < (yj - yi) * (lon - xi) / ((xj - xi) or 1e-12) + yi:
            hit = not hit
        j = i
    return hit


LOOKUPS: dict[str, Callable[[], Callable[[Client, Any], list[Branch]]]] = {
    "seoudi": lambda: Magento("seoudi"),
    "spinneys": lambda: Magento("spinneys"),
    "hyperone": lambda: Magento("hyperone"),
    "metro": Metro,
    "oscar": Oscar,
    "gourmet": Gourmet,
}
# What each lookup reads, for robots.check
ADDRESSES: dict[str, list[str]] = {
    **{store: [url] for store, url in MAGENTO.items()},
    "metro": [f"{Metro.BASE}/select-my-branch", f"{Metro.BASE}/select-my-branch2"],
    "oscar": [f"{OSCAR_BASE}/GetRegions"],
    "gourmet": [f"{Gourmet.BASE}/boundarycollection/", f"{Gourmet.BASE}/switch/"],
}
CENTRE_ONLY = {"oscar"}   # local polygon test: the centre is exact enough and costs nothing extra


async def check_rules(store: str) -> None:
    async with httpx.AsyncClient(headers=HEADERS, timeout=60) as client:
        await robots.check(client, *ADDRESSES[store], pace=REQUEST_DELAY)


def resolve(stores: list[str], neighbourhoods: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """
    store → {"branches": {code: name}, "coverage": {neighbourhood: [codes]}}, without the stores whose
    lookup fails or names no branch at all: what we saved about those stays. (Spinneys changed its
    lookup in December 2026. We took the empty answers for "delivers nowhere", and its stock per
    branch was gone.)
    """
    c = Client()
    out: dict[str, dict[str, Any]] = {}
    for store in stores:
        names: dict[str, str] = {}
        cov: dict[str, set[str]] = defaultdict(set)
        try:
            asyncio.run(check_rules(store))
            lookup = LOOKUPS[store]()
            for n in neighbourhoods:
                places: list[Any] = [(n["lat"], n["lon"])] if store in CENTRE_ONLY else sample_points(n["lat"], n["lon"])
                if listed_as := LISTED.get(store, {}).get(n["slug"]):
                    places.append(listed_as)
                for place in places:
                    for code, name in lookup(c, place):
                        names.setdefault(code, name)
                        cov[n["slug"]].add(code)
                log.info("[%s → %s] %s", store.upper(), n["slug"],
                         ", ".join(names[x] for x in sorted(cov[n["slug"]])) or "—")
            if not names:
                raise RuntimeError("no branch delivers to any neighbourhood")
        except Exception as e:
            log.error("[%s] skipped, so its saved coverage stays: %r", store.upper(), e)
            continue
        out[store] = {"branches": names, "coverage": {k: sorted(v) for k, v in cov.items()}}
        log.info("[%s] %d branches serve %d of %d neighbourhoods", store.upper(), len(names),
                 sum(1 for v in cov.values() if v), len(neighbourhoods))
    return out


# ── database ──────────────────────────────────────────────────────────────────

def save(db: Any, neighbourhoods: list[dict[str, Any]], resolved: dict[str, dict[str, Any]]) -> None:
    # Each neighbourhood keeps a small fixed id: catalog.nb_any / nb_multi list these ids.
    ids = {n["slug"]: n["id"] for n in db.table("neighbourhoods").select("slug,id").execute().data}
    next_id = max([i for i in ids.values() if i is not None], default=0) + 1
    rows = []
    for n in neighbourhoods:
        if ids.get(n["slug"]) is None:
            ids[n["slug"]] = next_id
            next_id += 1
        rows.append({**{k: n[k] for k in ("slug", "name", "name_ar", "zone", "lat", "lon")}, "id": ids[n["slug"]]})
    db.table("neighbourhoods").upsert(rows).execute()
    vendors = {v["slug"]: v["id"] for v in db.table("vendors").select("id,slug").execute().data}
    for store, data in resolved.items():
        vid = vendors[store]
        existing = {b["code"]: b for b in db.table("branches").select("id,code,bit").eq("vendor_id", vid).execute().data}
        used = {b["bit"] for b in existing.values()}
        bits = {code: b["bit"] for code, b in existing.items()}
        for code in sorted(data["branches"]):
            if code not in bits:
                free = next((i for i in range(MAX_BIT + 1) if i not in used), None)
                if free is None:
                    raise RuntimeError(f"{store}: more than {MAX_BIT + 1} branches")
                bits[code] = free
                used.add(free)
        rows = [{"vendor_id": vid, "code": code, "name": data["branches"].get(code) or code, "bit": bits[code],
                 "active": code in data["branches"]} for code in bits]
        db.table("branches").upsert(rows, on_conflict="vendor_id,code").execute()
        coverage = [{"neighbourhood": slug, "vendor_id": vid,
                     "branch_mask": sum(1 << bits[c] for c in codes)}
                    for slug, codes in data["coverage"].items() if codes]
        db.table("coverage").delete().eq("vendor_id", vid).execute()
        if coverage:
            db.table("coverage").insert(coverage).execute()
        log.info("[%s] saved %d branches, coverage for %d neighbourhoods", store.upper(), len(rows), len(coverage))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--stores", default=",".join(LOOKUPS))
    args = parser.parse_args()
    stores = [s for s in args.stores.split(",") if s]
    unknown = set(stores) - set(LOOKUPS)
    if unknown:
        parser.error(f"unknown store(s): {', '.join(sorted(unknown))}")
    neighbourhoods = json.loads(NEIGHBOURHOODS.read_text())
    resolved = resolve(stores, neighbourhoods)
    if args.dry_run:
        print(json.dumps(resolved, ensure_ascii=False, indent=1))
    else:
        save(create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"]), neighbourhoods, resolved)
    return 0 if len(resolved) == len(stores) else 1


if __name__ == "__main__":
    sys.exit(main())
