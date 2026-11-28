-- v3: parsed product attributes, unified taxonomy, and a precomputed catalog the site reads from.

-- ─── products: short public id + parsed attributes ──────────────────────────

alter table products
    add column num         bigint generated always as identity,
    add column subcategory text,
    add column aisle       text,
    add column shelf       text,
    add column size_qty    numeric(12, 3),
    add column size_unit   text,            -- 'g' | 'ml' | 'pc'
    add column pack_count  int not null default 1;

create unique index products_num_idx on products (num);

-- Bulk-updates parsed attributes and group assignments. Called by build_catalog.py.
create or replace function set_product_attrs(rows jsonb)
returns void
language sql
security definer
set search_path = public
as $$
    update products p
       set aisle      = r.aisle,
           shelf      = r.shelf,
           size_qty   = r.size_qty,
           size_unit  = r.size_unit,
           pack_count = coalesce(r.pack_count, 1),
           group_id   = r.group_id
      from jsonb_to_recordset(rows) as r(
           id uuid, aisle text, shelf text, size_qty numeric, size_unit text,
           pack_count int, group_id uuid)
     where p.id = r.id;
$$;

revoke execute on function set_product_attrs(jsonb) from public, anon, authenticated;

-- ─── catalog: one row per comparable item, rebuilt after every scrape ────────

create table catalog (
    key            uuid primary key,            -- group anchor product id
    num            bigint not null unique,      -- anchor's public id, used in URLs
    slug           text not null,
    title          text not null,
    brand          text,
    image_url      text,
    aisle          text,
    shelf          text,
    size_label     text,
    vendors        text[] not null,
    n_stores       int not null,
    best_price     numeric(10, 2) not null,
    best_vendor    text not null,
    max_price      numeric(10, 2) not null,
    saving         numeric(10, 2) not null default 0,
    saving_pct     numeric(5, 1) not null default 0,
    unit_price     numeric(12, 2),
    unit           text,                        -- 'kg' | 'L' | 'pc'
    sale_pct       numeric(5, 1) not null default 0,
    sale_vendor    text,
    drop_pct       numeric(5, 1) not null default 0,
    drop_amount    numeric(10, 2),
    drop_vendor    text,
    drop_at        timestamptz,
    rise_pct       numeric(5, 1) not null default 0,
    rise_at        timestamptz,
    offers         jsonb not null,
    first_seen_at  timestamptz,
    built_at       timestamptz not null
);

create index catalog_aisle_idx      on catalog (aisle, shelf);
create index catalog_sale_idx       on catalog (sale_pct desc);
create index catalog_saving_idx     on catalog (saving_pct desc) where n_stores > 1;
create index catalog_drop_idx       on catalog (drop_at desc) where drop_pct > 0;
create index catalog_vendors_idx    on catalog using gin (vendors);
create index catalog_title_trgm_idx on catalog using gin (title gin_trgm_ops);
create index catalog_built_idx      on catalog (built_at);

-- ─── site_stats: small JSON blobs for headline numbers and store comparisons ──

create table site_stats (
    key        text primary key,
    value      jsonb not null,
    updated_at timestamptz not null default now()
);

-- Daily snapshot per store & aisle: how far above the cheapest store it prices shared items.
create table store_index (
    day     date not null,
    vendor  text not null,
    aisle   text not null,              -- 'all' for the overall index
    premium numeric(6, 2) not null,     -- avg % above cheapest on shared items
    cheapest_share numeric(5, 1) not null,
    n       int not null,
    primary key (day, vendor, aisle)
);

alter table catalog     enable row level security;
alter table site_stats  enable row level security;
alter table store_index enable row level security;

-- ─── retire v2 helpers the site no longer uses ───────────────────────────────

drop view if exists group_summary;
drop view if exists previous_prices;
drop function if exists set_product_groups(jsonb, boolean);
