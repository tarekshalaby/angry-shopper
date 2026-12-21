"""
Is the website's data fresh? Prints one line per problem and exits 1 if there is any.

Used by .github/workflows/health.yml, which opens a GitHub issue (an email to the owner) while
problems last and closes it when they're gone.

Usage:
    python scraper/health.py [--url https://theangryshopper.com/api/health]
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone

import httpx

STORES = ("gourmet", "hyperone", "seoudi", "spinneys", "metro", "talabat", "carrefour", "breadfast", "oscar")

# Scrapes are scheduled twice a day; GitHub often starts them 2–3 h late and they take ~2 h.
# Missing one run is tolerated, two in a row is a problem.
SITE_MAX_AGE = timedelta(hours=26)
STORE_MAX_AGE = timedelta(hours=36)


def age(ts: str | None, now: datetime) -> timedelta | None:
    if not ts:
        return None
    return now - datetime.fromisoformat(ts.replace("Z", "+00:00"))


def fmt(d: timedelta) -> str:
    hours = d.total_seconds() / 3600
    return f"{hours:.0f} h" if hours < 48 else f"{hours / 24:.1f} days"


def check(url: str) -> list[str]:
    try:
        r = httpx.get(url, timeout=60, headers={"User-Agent": "AngryShopper-health/1.0 (+https://theangryshopper.com)"})
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        return [f"The site's health endpoint failed: {e!r}"]

    now = datetime.now(timezone.utc)
    problems = []
    built = age(data.get("built_at"), now)
    if built is None:
        problems.append("The site has no data (nothing synced yet).")
    elif built > SITE_MAX_AGE:
        problems.append(f"Prices on the site were last rebuilt {fmt(built)} ago ({data['built_at']}).")
    stores = data.get("stores") or {}
    hidden = data.get("hidden") or {}
    for slug in STORES:
        seen = age(stores.get(slug), now)
        note = " Hidden from the site until it works again." if slug in hidden else ""
        if seen is None:
            problems.append(f"{slug}: no successful scrape on record.{note}")
        elif seen > STORE_MAX_AGE:
            problems.append(f"{slug}: last successful scrape {fmt(seen)} ago ({stores[slug]}).{note}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="https://theangryshopper.com/api/health")
    problems = check(parser.parse_args().url)
    for p in problems:
        print(f"- {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
