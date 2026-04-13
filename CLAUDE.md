# AngryShopper — CLAUDE.md

Grocery price comparison platform for Cairo, Egypt. Scrapes multiple stores on Talabat and lets users compare prices across stores and track changes over time.

**Rebuild status**: Phase 1 only — scraper + database. No frontend until scraper runs end-to-end and `price_history` has real data.

---

## Tech stack

| Layer | Choice |
|---|---|
| Scraper | Python 3.11+, `httpx` (async), `supabase-py` |
| Database | Supabase (PostgreSQL) |
| Frontend | Next.js 14 App Router — **not started yet** |
| Hosting | Scraper on cron, frontend on Vercel |

---

## Talabat API

All requests require `User-Agent: Mozilla/5.0`. No auth token needed. Rate limit: **1.5 s between requests**.

### List endpoint — all items in a subcategory
```
GET https://www.talabat.com/_next/data/manifests/grocery-items.json
  ?aid=8208
  &countrySlug=egypt
  &vertical=grocery
  &branchId={branchId}
  &branchSlug={branchSlug}
  &categorySlug={categorySlug}
  &subCategorySlug={subCategorySlug}
  &page={page}       ← 1-indexed
```
- Items: `response["pageProps"]["initialState"]["itemsData"]["items"]`
- Page count: `response["pageProps"]["initialState"]["itemsData"]["pageCount"]`
- Each page returns 24 items. Loop pages 1 → pageCount.

### Detail endpoint — single item (needed for image)
```
GET https://www.talabat.com/_next/data/manifests/grocery-item.json
  ?aid=8208
  &countrySlug=egypt
  &vertical=grocery
  &branchId={branchId}
  &branchSlug={branchSlug}
  &itemSlug={item["slug"]}
  &itemSku={item["sku"]}
```
- Image: `response["pageProps"]["initialState"]["item"]["image"]`

### Item fields (from list endpoint)
```
id, dhVendorId, title, slug, description,
price, originalPrice, discount, discountPercentage,
images[], stockAmount, categoryId, sku, attributes[]
```

---

## Scraper logic

```
for each vendor:
  for each branch of that vendor:
    for each category (where scrape = true):
      for each subcategory of that category:
        for each page (1 → pageCount):
          GET grocery-items.json → items[]
          for each item:
            if item not in DB (match by sku + vendor_id):
              GET grocery-item.json → fetch image
              INSERT into products
            INSERT into price_history  ← always, every run
```

**Never update prices in place. Always insert a new `price_history` row.**

---

## Database schema

```sql
vendors        (id uuid PK, name text, slug text)
branches       (id uuid PK, vendor_id → vendors, name text,
                talabat_branch_id text, branch_slug text)
categories     (id uuid PK, name text, slug text, scrape bool default true)
subcategories  (id uuid PK, category_id → categories, name text, slug text)
products       (id uuid PK, sku text, title text, slug text, description text,
                image_url text, vendor_id → vendors, branch_id → branches,
                subcategory_id → subcategories, created_at timestamptz)
price_history  (id uuid PK, product_id → products, vendor_id → vendors,
                price numeric, original_price numeric, discount numeric,
                discount_pct numeric, scraped_at timestamptz default now())
```

**Key indexes:**
- `products(sku, vendor_id)` — fast new-product lookup
- `price_history(product_id, scraped_at desc)` — trend queries

---

## Vendors & branches

| Vendor | Branch | Branch ID | Branch Slug |
|---|---|---|---|
| Talabat Mart | Talabat Mart Dokki | 613174 | DOKKI-EL-GALAA-SQUARE |
| Spinneys | Spinneys Dokki | 726848 | spinneys-dokki |
| Metro | Metro Thawra | 750040 | metro-market-thawra-m035 |
| Gourmet | Gourmet Dokki | 670926 | gourmet-food-stores-dokki |
| Kheir Zaman | Kheir Zaman Mesaha | 747007 | kheir-zaman-mesaha--dokki |

---

## Categories (52 total, all scrape=true by default)

Each vendor uses a subset of categories. Categories are vendor-agnostic in the DB — the subcategory→category link is what matters for routing API calls.

Notable: some category names differ by vendor (e.g. "Fruit & Veg" vs "Fruits & Vegetables") but these are the same logical category. The CSV data is the source of truth.

---

## Subcategories (287 total)

Subcategories link to categories. Some subcategory slugs appear under multiple categories (e.g. `cheese-labneh` appears under both `cold-cuts-deli` and `deli`). The seed script deduplicates by (slug, category_id).

---

## Environment variables

```
SUPABASE_URL=...
SUPABASE_KEY=...   # service role key (bypasses RLS)
```

---

## Project layout

```
Angry Shopper/
├── CLAUDE.md                  ← this file
├── README.md
├── .env                       ← not committed
├── supabase/
│   └── migrations/
│       └── 001_initial.sql
├── scripts/
│   └── seed.py                ← loads CSVs into Supabase
└── scraper/
    └── main.py                ← async scraper
```

---

## Coding conventions

- Python type hints throughout
- `httpx.AsyncClient` for all HTTP (not `requests`)
- `supabase-py` for all DB operations
- Log format: `[VENDOR → BRANCH → CATEGORY → SUBCATEGORY] page N/M — X items`
- Errors: log and continue — never crash the whole run
- 1.5 s delay between every HTTP request (`asyncio.sleep(1.5)`)
- Never update price in place — always insert `price_history`
- All secrets via environment variables, loaded with `python-dotenv`

---

## Phase 2 (not started)

Next.js 14 App Router frontend on Vercel. Do not build until:
1. Scraper runs end-to-end without errors
2. `price_history` table has real data from at least one full run
