# AngryShopper

Grocery price comparison for Cairo, Egypt. Scrapes Talabat stores and tracks prices over time.

**Current phase: scraper only.** Frontend comes after the scraper runs end-to-end.

---

## Setup

### 1. Python environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install httpx supabase python-dotenv
```

### 2. Environment variables

Create `.env` in the project root:

```
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=eyJ...   # service role key — Settings → API → service_role
```

### 3. Run the migration

Copy the contents of `supabase/migrations/001_initial.sql` and run it in the **Supabase SQL editor** (Dashboard → SQL Editor → New query).

### 4. Seed the database

This loads vendors, branches, categories, and subcategories from the source CSVs.

The script expects the CSVs in `~/Downloads/` with their original filenames. Edit the paths at the top of `scripts/seed.py` if yours differ.

```bash
python scripts/seed.py
```

Expected output: a line per vendor, branch, category, and subcategory confirming insertion.

### 5. Run the scraper

```bash
python scraper/main.py
```

The scraper reads all data from Supabase (not from CSVs), then crawls every vendor → branch → category → subcategory combination. Progress is logged to stdout:

```
10:23:01  INFO     [Talabat Mart → Talabat Mart Dokki → Fruit & Veg → Fresh Fruit] page 1/3 — 24 items
10:23:03  INFO     [Talabat Mart → Talabat Mart Dokki → Fruit & Veg → Fresh Fruit]  + new product: El Nour Fresh Banana, 1kg (sku=12345)
```

A full run across all vendors, branches, categories, and subcategories takes several hours due to the 1.5 s rate-limit delay between requests.

---

## How it works

- **List endpoint**: fetches paginated items per subcategory (24 items/page)
- **Detail endpoint**: called once per *new* product to get its image URL
- **price_history**: a row is inserted on every scraper run — prices are never updated in place
- **products**: inserted once when first seen (matched by `sku + vendor_id`); never updated

---

## Scheduling

To run daily, add a cron job:

```
0 3 * * * cd /path/to/project && .venv/bin/python scraper/main.py >> logs/scraper.log 2>&1
```

---

## Project layout

```
Angry Shopper/
├── CLAUDE.md                  ← architecture reference for Claude
├── README.md
├── .env                       ← not committed
├── supabase/
│   └── migrations/
│       └── 001_initial.sql    ← run once in Supabase SQL editor
├── scripts/
│   └── seed.py                ← seed DB from CSVs
└── scraper/
    └── main.py                ← async scraper
```
