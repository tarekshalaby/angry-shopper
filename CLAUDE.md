# AngryShopper — CLAUDE.md

Grocery price comparison for Cairo, Egypt. Scrapes supermarket websites twice a day, matches the
same product across stores (by barcode), and shows where it's cheapest plus price history.

---

## Tech stack

| Layer | Choice |
|---|---|
| Scrapers | Python 3.12, `httpx` (async), `supabase-py` |
| Database | Supabase free tier (PostgreSQL), project ref `ccqcgcdcsnyzklfyoxec` |
| Schedule | GitHub Actions, 03:00 and 15:00 UTC (`.github/workflows/scrape.yml`); repo is public, so minutes are free |
| Frontend | Next.js 16 App Router in `web/`, deployed to Cloudflare Workers via OpenNext |

---

## Stores

| Vendor | Source | Barcodes |
|---|---|---|
| Gourmet | Magento GraphQL `gourmetegypt.com/graphql` | SKU is EAN |
| Hyper One | Magento GraphQL `mcprod.hyperone.com.eg/graphql` | SKU is EAN |
| Seoudi | Magento GraphQL `mcprod.seoudisupermarket.com/graphql` | SKU is EAN |
| Spinneys | Magento GraphQL `mcprod.spinneys-egypt.com/graphql` | `alternative_skus` attribute |
| Metro | HTML pages on `metro-markets.com` | none — title matching |
| Talabat Mart | `talabat.com/_next/data/manifests/grocery-items.json`, one branch (Dokki El Galaa, 613174 / aid 8208), one request per shelf page | GTIN in item `attributes` |
| Carrefour | Same Talabat JSON as Talabat Mart, Carrefour Obour Hypermarket storefront (743106 / aid 8035); `talabat.py --store carrefour` | GTIN in item `attributes` |
| Breadfast | JSON the app reads: `breadfast.com/warehouses-service/warehouses/subcategories[/{shelf}]`, one dark store (`WAREHOUSE_ID`), no login | none — title matching |
| Oscar | JSON its (Flutter) app reads over plain HTTP: `92.205.179.211:777/api/service/new/…` (`LoadConfig` → categories, `CatalogSubs`, `GetProductsPaginationNew`), app key in the URL, no login; prices are chain-wide | photo file name is the barcode |

- Magento: list everything with `products(search: "")`, 500 per page. Search caps at 10,000
  results; above that (Seoudi) the scraper walks top-level categories instead.
- talabat.com blocks scripts from the developer's home network but answers honestly-identified requests from
  GitHub Actions; test Talabat changes there, and never disguise requests to get past a block.
- carrefouregypt.com drops automated requests (Akamai) from home and from Actions, so Carrefour
  comes from its Talabat storefront instead. Rabbit (app-only) is not covered. Breadfast's endpoints were found by
  capturing the app's traffic; don't call its origin `api.breadfast.com` directly.
- oscarstores.com's certificate expired (Sep 2026); don't scrape it with certificate checks off. Its app
  ignores the iPhone proxy (Flutter), so it was captured with mitmproxy's WireGuard mode. Oscar photos are
  plain HTTP, so the site shows them through `/api/oscar-img/[file]` (`web/lib/images.ts`), which fetches
  `http://www.oscarstores.com/Content/Products/…` (Workers can't fetch a bare IP).

---

## Pipeline

```
scraper/magento.py        → Gourmet, Hyper One, Seoudi, Spinneys (concurrently)
scraper/metro.py          → Metro
scraper/talabat.py        → Talabat Mart (one branch), then Carrefour (`--store carrefour`)
scraper/breadfast.py      → Breadfast (one dark store)
scraper/oscar.py          → Oscar (chain-wide prices)
scraper/branches.py       → (weekly) which branch serves each neighbourhood → `branches`, `coverage`
scraper/build_catalog.py  → classify, link stores, deals, stats → `catalog` + `site_stats`
```
- `store_db.py`: shared upsert / change-only price history.
- `parse.py`: pack size, pack count, unit price, name tokens from titles.
- `taxonomy.py`: 14 aisles / shelves. Rules first (store category → candidate aisles,
  keyword rules → shelf), then a naive Bayes model trained on rule results fills in
  promo/missing categories and excludes non-grocery (electronics, homeware, toys).
- Linking: barcode edges first, then strict title edges (same first word, same pack
  size & numbers, Jaccard ≥ 0.75 with only "noise" words differing). Greedy merge; a
  group never has two products from one store or prices more than ~2× apart.
- Deals: `gap_score` (cheaper elsewhere), `sale_score` (store promo, weighed items with
  40%+ "discounts" ignored), `drop_score` (our own 7-day history). Non-food weighted 0.6.

**Write only what changed** — the Supabase free tier (Nano) has a small disk-I/O budget, and
rewriting all 57k products + 35k catalog rows a few times exhausted it (queries then time out
for hours). So:
- `products` rows are only written when new or changed (scrapers compare the generated
  `row_hash` column with `store_db.row_hash`, so they don't download whole rows; keep the
  SQL and Python formulas in sync); products a store stops listing get
  `delisted_at` (skipped if a scrape saw < 90% of the listed products).
- `price_history` gets a row only for new products or price changes.
- `catalog` rows carry `content_hash`; only changed rows are upserted, vanished keys deleted.
- build_catalog writes product aisle/size/group only for products where they changed.
- All reads use keyset pagination (`fetch_all` in store_db.py); writes split in half and
  retry on statement timeouts. Avoid ad-hoc full rebuilds in a loop.

## Branches and neighbourhoods

Seoudi, Spinneys, Hyper One, Gourmet and Metro list nearly everything as in stock unless asked about one
branch; prices are the same at every branch. So:
- `scraper/branches.py` (weekly, `.github/workflows/coverage.yml`) asks each store's own "who serves
  this point?" lookup for 5 points in each of the 53 neighbourhoods in `scraper/data/neighbourhoods.json`
  (Magento `findStore(lat,lng)`, Metro `POST /select-my-branch2`, Oscar's zone polygons, Gourmet's zone
  polygons from `/ge_location/location/boundarycollection/` then `…/switch/` once per zone) → tables
  `neighbourhoods` (fixed small `id`), `branches` (fixed `bit` 0–52 per store), `coverage` (mask).
- Scrapers ask every delivering branch what it stocks and write `products.branch_mask`; `in_stock`
  = some delivering branch has it. Magento: `sourcecode` header (Gourmet ignores it and reads the
  `context_ge_msi_source_code` cookie instead), always POST (the CDNs cache GET by URL and ignore the
  header — a GET with the header once poisoned Hyper One's cache). Metro: one
  session per branch via `POST /choose-my-branch2`, ~9 min each, so all 21 take over 3 h (past the
  job limit): each run crawls the next 10 in rotation (≤ 95 min) and keeps the stored bits of the
  rest; a failed branch keeps its old bits. Prices come from the full catalogue every run.
- `build_catalog.py` writes `catalog.nb_any` / `nb_multi` (neighbourhood ids where 1 / 2+ stores can
  deliver); offers carry `branches` (the mask). The site's header picker sets an `area` cookie;
  `web/lib/area.ts` filters (`contains` on nb_*) and re-prices offers with BigInt masks.
- Not mapped yet: Talabat Mart, Carrefour, Breadfast (Dokki branch, shown everywhere). Oscar uses its zones only (its stock barely varies by zone). Store rankings on
  /stores are still for all of Cairo.

## Database

Migrations in `supabase/migrations/` (run in the Supabase SQL editor). `supabase/legacy_v1/`
holds the old Talabat-era schema for reference only.

- `vendors`, `products` (unique `vendor_id, sku`; `num` public id, `barcode`, `group_id`,
  aisle/shelf, parsed size, current price, `last_seen_at`)
- `price_history` (change-only), `scrape_runs`
- `catalog`: one row per comparable item (group), everything the site lists — the site
  reads only this, `site_stats` (overview + taxonomy, store stats), `store_index`, and
  `price_history` for charts
- RPC: `set_product_attrs(rows jsonb)` — used by build_catalog.py
- `product_links` and the `latest_prices` view are legacy (unused)
- RLS is on for every table; only the service-role key (scrapers + server-side frontend) reads/writes.

---

## Conventions

- Python type hints; `httpx.AsyncClient` for HTTP; 1.5 s between requests per host
- Log format: `[VENDOR → CATEGORY] page N/M — X items`
- Errors: log and continue — one store failing never stops the others
- Secrets via env vars (`SUPABASE_URL`, `SUPABASE_KEY`; web uses `NEXT_PUBLIC_SUPABASE_URL`,
  `SUPABASE_SERVICE_KEY`), loaded with `python-dotenv` locally and repo secrets in Actions

---

## Website (web/)

Mobile-first, bottom tab bar on phones. Pages: `/` (deals-led home), `/deals?type=gap|sale|drop`,
`/aisles`, `/aisles/[aisle]`, `/aisles/[aisle]/[shelf]`, `/p/[num]/[slug]`, `/stores`,
`/stores/[store]`, `/search`, `/list` (localStorage shopping list + `/api/items`), `/about`.
All pages render per request (`force-dynamic`): there's no ISR cache on Workers. Database reads go
through Cloudflare's per-data-centre cache for 30 min (`web/lib/supabase.ts`) — crawlers spread
over many Worker instances, and without it the free tier's 5 GB/month egress ran out. `lib/memo.ts`
adds a per-instance layer; it must only share settled values (Workers drop a promise when the
request that created it ends).
Deploy: `npm --prefix web run deploy` (needs `wrangler` login; `SUPABASE_SERVICE_KEY` is a
Worker secret, `NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SITE_URL` are build-time values).
