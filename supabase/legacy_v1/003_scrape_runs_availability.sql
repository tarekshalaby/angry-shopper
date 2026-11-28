-- Migration 003: scrape run tracking, availability, and vendor-subcategory scoping
--
-- Changes:
--   1. scrape_runs         — records every scraper execution
--   2. price_history       — adds run_id, stock_amount, and a unique constraint
--                            so the same product is recorded once per run per vendor
--   3. subcategory_vendors — links each subcategory to the vendors that carry it,
--                            so the scraper only hits valid combinations
--   4. current_prices view — fast "latest price + availability" for every product
--                            at every vendor (used by every frontend query)

-- ─── 1. scrape_runs ───────────────────────────────────────────────────────────

create table if not exists scrape_runs (
    id          uuid        primary key default gen_random_uuid(),
    started_at  timestamptz not null    default now(),
    finished_at timestamptz,
    status      text        not null    default 'running'
    -- status values: 'running' | 'done' | 'error'
);

-- ─── 2. price_history additions ──────────────────────────────────────────────

alter table price_history
    add column if not exists run_id       uuid references scrape_runs(id),
    add column if not exists stock_amount int;

-- One row per product per vendor per run.
-- ON CONFLICT DO NOTHING in the scraper ensures idempotency if a product
-- appears in multiple subcategories within the same run.
alter table price_history
    drop constraint if exists price_history_product_vendor_run_key;

alter table price_history
    add constraint price_history_product_vendor_run_key
    unique (product_id, vendor_id, run_id);

-- ─── 3. subcategory_vendors ───────────────────────────────────────────────────

create table if not exists subcategory_vendors (
    subcategory_id uuid not null references subcategories(id) on delete cascade,
    vendor_id      uuid not null references vendors(id)       on delete cascade,
    primary key (subcategory_id, vendor_id)
);

-- ─── 4. current_prices view ───────────────────────────────────────────────────
-- Returns the most recent price_history row per (product, vendor).
-- "Available" means a row exists here AND stock_amount > 0 (or stock_amount is null,
-- which means the API didn't report stock — treat as available).

create or replace view current_prices as
select distinct on (product_id, vendor_id)
    product_id,
    vendor_id,
    price,
    original_price,
    discount,
    discount_pct,
    stock_amount,
    scraped_at,
    run_id
from price_history
order by product_id, vendor_id, scraped_at desc;
