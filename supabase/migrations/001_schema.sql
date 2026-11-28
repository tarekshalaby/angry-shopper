-- AngryShopper v2 schema: direct store APIs, barcode matching, change-only price history.

create extension if not exists pgcrypto;
create extension if not exists pg_trgm;

-- ─── vendors ─────────────────────────────────────────────────────────────────

create table vendors (
    id       uuid primary key default gen_random_uuid(),
    name     text not null,
    slug     text not null unique,
    platform text not null,          -- 'magento' | 'metro'
    base_url text not null
);

insert into vendors (name, slug, platform, base_url) values
    ('Gourmet',   'gourmet',  'magento', 'https://gourmetegypt.com'),
    ('Hyper One', 'hyperone', 'magento', 'https://mcprod.hyperone.com.eg'),
    ('Seoudi',    'seoudi',   'magento', 'https://mcprod.seoudisupermarket.com'),
    ('Spinneys',  'spinneys', 'magento', 'https://mcprod.spinneys-egypt.com'),
    ('Metro',     'metro',    'metro',   'https://www.metro-markets.com');

-- ─── products (current state, updated in place every run) ───────────────────

create table products (
    id             uuid primary key default gen_random_uuid(),
    vendor_id      uuid not null references vendors(id) on delete cascade,
    sku            text not null,
    barcode        text,
    title          text not null,
    brand          text,
    category       text,
    url            text,
    image_url      text,
    price          numeric(10, 2),
    original_price numeric(10, 2),
    in_stock       boolean not null default true,
    first_seen_at  timestamptz not null default now(),
    last_seen_at   timestamptz not null default now(),
    unique (vendor_id, sku)
);

create index products_barcode_idx on products (barcode) where barcode is not null;
create index products_title_trgm_idx on products using gin (title gin_trgm_ops);
create index products_category_idx on products (category);

-- ─── price_history (one row per price change, never per run) ────────────────

create table price_history (
    id             bigint generated always as identity primary key,
    product_id     uuid not null references products(id) on delete cascade,
    vendor_id      uuid not null references vendors(id) on delete cascade,
    price          numeric(10, 2) not null,
    original_price numeric(10, 2),
    scraped_at     timestamptz not null default now()
);

create index price_history_product_scraped_idx on price_history (product_id, scraped_at desc);

-- ─── product_links (same real-world product at different vendors) ──────────

create table product_links (
    product_a_id uuid not null references products(id) on delete cascade,
    product_b_id uuid not null references products(id) on delete cascade,
    method       text not null,       -- 'barcode' | 'title'
    confidence   numeric(4, 3) not null default 1,
    created_at   timestamptz not null default now(),
    primary key (product_a_id, product_b_id),
    check (product_a_id < product_b_id)
);

create index product_links_b_idx on product_links (product_b_id);

-- ─── scrape_runs ─────────────────────────────────────────────────────────────

create table scrape_runs (
    id            uuid primary key default gen_random_uuid(),
    vendor_id     uuid references vendors(id) on delete cascade,
    started_at    timestamptz not null default now(),
    finished_at   timestamptz,
    status        text not null default 'running',   -- 'running' | 'done' | 'error'
    products_seen int,
    price_changes int,
    error         text
);

-- ─── views used by the frontend ──────────────────────────────────────────────

-- Products seen in the last 3 days are treated as currently listed.
create view latest_prices with (security_invoker = true) as
select
    id as product_id,
    vendor_id,
    price,
    original_price,
    case when original_price > price
         then round((1 - price / original_price) * 100, 2)
         else 0 end as discount_pct,
    last_seen_at as scraped_at
from products
where price is not null
  and in_stock
  and last_seen_at > now() - interval '3 days';

-- The price before the most recent change.
create view previous_prices with (security_invoker = true) as
select product_id, price, scraped_at
from (
    select product_id, price, scraped_at,
           row_number() over (partition by product_id order by scraped_at desc) as rn
    from price_history
) t
where rn = 2;

-- ─── security: only the service role (scraper + server-side frontend) has access

alter table vendors       enable row level security;
alter table products      enable row level security;
alter table price_history enable row level security;
alter table product_links enable row level security;
alter table scrape_runs   enable row level security;
