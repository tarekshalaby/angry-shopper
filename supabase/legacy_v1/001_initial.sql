-- AngryShopper initial schema
-- Run this in Supabase SQL editor or via `supabase db push`

create extension if not exists "pgcrypto";

-- ─── vendors ─────────────────────────────────────────────────────────────────

create table if not exists vendors (
    id   uuid primary key default gen_random_uuid(),
    name text not null,
    slug text not null unique
);

-- ─── branches ────────────────────────────────────────────────────────────────

create table if not exists branches (
    id                 uuid primary key default gen_random_uuid(),
    vendor_id          uuid not null references vendors(id) on delete cascade,
    name               text not null,
    talabat_branch_id  text not null,
    branch_slug        text not null,
    unique (vendor_id, talabat_branch_id)
);

-- ─── categories ──────────────────────────────────────────────────────────────

create table if not exists categories (
    id     uuid primary key default gen_random_uuid(),
    name   text not null,
    slug   text not null unique,
    scrape boolean not null default true
);

-- ─── subcategories ───────────────────────────────────────────────────────────

create table if not exists subcategories (
    id          uuid primary key default gen_random_uuid(),
    category_id uuid not null references categories(id) on delete cascade,
    name        text not null,
    slug        text not null,
    unique (category_id, slug)
);

-- ─── products ────────────────────────────────────────────────────────────────

create table if not exists products (
    id               uuid primary key default gen_random_uuid(),
    sku              text not null,
    title            text not null,
    slug             text not null,
    description      text,
    image_url        text,
    vendor_id        uuid not null references vendors(id) on delete cascade,
    branch_id        uuid not null references branches(id) on delete cascade,
    subcategory_id   uuid references subcategories(id) on delete set null,
    created_at       timestamptz not null default now(),
    unique (sku, vendor_id)
);

create index if not exists products_sku_vendor_idx
    on products (sku, vendor_id);

-- ─── price_history ───────────────────────────────────────────────────────────

create table if not exists price_history (
    id             uuid primary key default gen_random_uuid(),
    product_id     uuid not null references products(id) on delete cascade,
    vendor_id      uuid not null references vendors(id) on delete cascade,
    price          numeric(10, 2) not null,
    original_price numeric(10, 2),
    discount       numeric(10, 2),
    discount_pct   numeric(5, 2),
    scraped_at     timestamptz not null default now()
);

create index if not exists price_history_product_scraped_idx
    on price_history (product_id, scraped_at desc);

create index if not exists price_history_vendor_scraped_idx
    on price_history (vendor_id, scraped_at desc);
