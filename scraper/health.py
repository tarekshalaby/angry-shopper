"""
Is the website's data fresh? Prints one line per problem and exits 1 if there is any.

Used by .github/workflows/health.yml, which opens a GitHub issue (an email to the owner) while
problems last and closes it when they're gone. It also has the stores read again that the last
reading missed: --missed-since prints those.

Usage:
    python scraper/health.py [--url https://theangryshopper.com/api/health] [--missed-since 2026-12-29T21:41:33Z]
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

STORES = ("gourmet", "hyperone", "seoudi", "spinneys", "metro", "talabat", "carrefour", "breadfast", "oscar")

# Scrapes are scheduled twice a day; GitHub often starts them 2–3 h late and they take ~2 h.
# Missing one run is tolerated, two in a row is a problem.
SITE_MAX_AGE = timedelta(hours=26)
STORE_MAX_AGE = timedelta(hours=36)


def when(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def fmt(d: timedelta) -> str:
    hours = d.total_seconds() / 3600
    return f"{hours:.0f} h" if hours < 48 else f"{hours / 24:.1f} days"


def fetch(url: str) -> dict[str, Any]:
    r = httpx.get(url, timeout=60, headers={"User-Agent": "AngryShopper-health/1.0 (+https://theangryshopper.com)"})
    r.raise_for_status()
    return r.json()


def check(data: dict[str, Any], now: datetime) -> list[str]:
    problems = []
    built = data.get("built_at")
    if not built:
        problems.append("The site has no data (nothing synced yet).")
    elif now - when(built) > SITE_MAX_AGE:
        problems.append(f"Prices on the site were last rebuilt {fmt(now - when(built))} ago ({built}).")
    stores = data.get("stores") or {}
    hidden = data.get("hidden") or {}
    for slug in STORES:
        seen = stores.get(slug)
        note = " Hidden from the site until it works again." if slug in hidden else ""
        if not seen:
            problems.append(f"{slug}: no successful scrape on record.{note}")
        elif now - when(seen) > STORE_MAX_AGE:
            problems.append(f"{slug}: last successful scrape {fmt(now - when(seen))} ago ({seen}).{note}")
    return problems


def missed(data: dict[str, Any], since: datetime) -> list[str]:
    """The stores that a reading started at `since` didn't get. Hidden ones have failed for days: for them the
    regular readings are enough."""
    stores = data.get("stores") or {}
    hidden = data.get("hidden") or {}
    return [slug for slug in STORES if slug not in hidden and stores.get(slug) and when(stores[slug]) < since]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="https://theangryshopper.com/api/health")
    parser.add_argument("--missed-since", type=when, metavar="TIME",
                        help="only print the stores that the reading started at TIME didn't get")
    args = parser.parse_args()
    if args.missed_since:
        print(" ".join(missed(fetch(args.url), args.missed_since)))
        return 0
    try:
        problems = check(fetch(args.url), datetime.now(timezone.utc))
    except (httpx.HTTPError, ValueError) as e:
        problems = [f"The site's health endpoint failed: {e!r}"]
    for p in problems:
        print(f"- {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
