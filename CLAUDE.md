# AngryShopper — CLAUDE.md

Grocery price comparison for Cairo, Egypt. Scrapes supermarket websites daily, matches the
same product across stores (by barcode), and shows where it's cheapest plus price history.

---

## Tech stack

| Layer | Choice |
|---|---|
| Scrapers | Python 3.12, `httpx` (async), `supabase-py` |
| Database | Supabase free tier (PostgreSQL), project ref `ccqcgcdcsnyzklfyoxec` |
| Schedule | GitHub Actions, daily 03:00 UTC (`.github/workflows/scrape.yml`) |
| Frontend | Next.js 16 App Router in `web/` (see `web/AGENTS.md`) |

---

## Stores

| Vendor | Source | Barcodes |
|---|---|---|
| Gourmet | Magento GraphQL `gourmetegypt.com/graphql` | SKU is EAN |
| Hyper One | Magento GraphQL `mcprod.hyperone.com.eg/graphql` | SKU is EAN |
| Seoudi | Magento GraphQL `mcprod.seoudisupermarket.com/graphql` | SKU is EAN |
| Spinneys | Magento GraphQL `mcprod.spinneys-egypt.com/graphql` | `alternative_skus` attribute |
| Metro | HTML pages on `metro-markets.com` | none — title matching |

- Magento: list everything with `products(search: "")`, 500 per page. Search caps at 10,000
  results; above that (Seoudi) the scraper walks top-level categories instead.
- Talabat (old source) is dropped: its `_next/data` grocery endpoints now redirect to the homepage.
- Carrefour (Akamai), Breadfast/Rabbit (app-only) are not scrapable without much more work.

---

## Pipeline

```
scraper/magento.py        → Gourmet, Hyper One, Seoudi, Spinneys (concurrently)
scraper/metro.py          → Metro
scraper/link_products.py  → product_links (barcode, then title) + products.group_id
```
Shared DB code: `scraper/store_db.py`.

**Price storage rule:** `products` holds the current price (updated in place every run).
A `price_history` row is written only when a product is new or its price changed.
This keeps the DB well under the 0.5 GB free limit — the old "insert every run" design hit 2 GB.

---

## Database

Migrations in `supabase/migrations/` (run in the Supabase SQL editor). `supabase/legacy_v1/`
holds the old Talabat-era schema for reference only.

- `vendors`, `products` (unique `vendor_id, sku`; `barcode`, `group_id`, current price, `last_seen_at`)
- `price_history` (change-only), `product_links`, `scrape_runs`
- Views: `latest_prices` (products seen in last 3 days), `previous_prices`, `group_summary`
- RPC: `set_product_groups(groups jsonb, reset bool)` — used by the linker
- RLS is on for every table; only the service-role key (scrapers + server-side frontend) reads/writes.

---

## Conventions

- Python type hints; `httpx.AsyncClient` for HTTP; 1.5 s between requests per host
- Log format: `[VENDOR → CATEGORY] page N/M — X items`
- Errors: log and continue — one store failing never stops the others
- Secrets via env vars (`SUPABASE_URL`, `SUPABASE_KEY`; web uses `NEXT_PUBLIC_SUPABASE_URL`,
  `SUPABASE_SERVICE_KEY`), loaded with `python-dotenv` locally and repo secrets in Actions
