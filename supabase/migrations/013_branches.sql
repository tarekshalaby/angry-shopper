-- Per-branch availability: which branch of each store delivers to which neighbourhood, and which
-- branches have each product in stock. Written by scraper/branches.py (neighbourhoods, branches,
-- coverage) and the store scrapers (products.branch_mask). A product is available in a
-- neighbourhood when products.branch_mask & coverage.branch_mask <> 0.

create table if not exists neighbourhoods (
    slug    text primary key,
    name    text not null,
    name_ar text,
    zone    text,
    lat     double precision,
    lon     double precision
);

create table if not exists branches (
    id         serial primary key,
    vendor_id  uuid not null references vendors(id) on delete cascade,
    code       text not null,                  -- the store's own branch / source / zone code
    name       text,
    bit        smallint not null check (bit between 0 and 52),   -- exact as a JS number
    active     boolean not null default true,  -- false: no longer serves any neighbourhood we list
    updated_at timestamptz not null default now(),
    unique (vendor_id, code),
    unique (vendor_id, bit)
);

create table if not exists coverage (
    neighbourhood text not null references neighbourhoods(slug) on delete cascade,
    vendor_id     uuid not null references vendors(id) on delete cascade,
    branch_mask   bigint not null,
    primary key (neighbourhood, vendor_id)
);

-- Bit i set = in stock at the vendor's branch with bit i. Null = the store has no branch data
-- (one catalogue for everywhere it delivers), so in_stock alone decides.
alter table products add column if not exists branch_mask bigint;

alter table neighbourhoods enable row level security;
alter table branches enable row level security;
alter table coverage enable row level security;
