# AngryShopper

Grocery price comparison for Cairo, Egypt. Scrapes Gourmet, Hyper One, Seoudi, Spinneys and
Metro daily, matches identical products across stores by barcode, and tracks price changes.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # fill in SUPABASE_URL and the service-role SUPABASE_KEY
```

Run each file in `supabase/migrations/` in order in the Supabase SQL editor.

## Run

```bash
python scraper/magento.py          # Gourmet, Hyper One, Seoudi, Spinneys (~25 min)
python scraper/metro.py            # Metro (~10 min)
python scraper/build_catalog.py    # classify, match across stores, compute deals
```

`magento.py` accepts store slugs (`python scraper/magento.py gourmet`) and `--dry-run`.

In production these run daily via GitHub Actions (`.github/workflows/scrape.yml`), using the
`SUPABASE_URL` and `SUPABASE_KEY` repo secrets. Trigger a run manually with:

```bash
gh workflow run scrape.yml
```

## Frontend

```bash
cd web && npm install && npm run dev      # local
npm --prefix web run deploy               # Cloudflare Workers
```

Needs `web/.env.local` with `NEXT_PUBLIC_SUPABASE_URL`, `SUPABASE_SERVICE_KEY` and
`NEXT_PUBLIC_SITE_URL`. In production `SUPABASE_SERVICE_KEY` is a Worker secret.
