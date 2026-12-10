-- The site's own copy of what it shows (Cloudflare D1). Supabase stays the scrapers' working
-- database; build_catalog.py pushes what changed here through /api/sync after every scrape, so
-- page views and crawlers never touch Supabase (its free plan has 5 GB of egress a month).
--
-- JSON columns (vendors, offers, nb_any, nb_multi, value) hold JSON text.

create table catalog (
  key           text primary key,          -- products.id of the group's anchor
  num           integer not null,          -- public id in /p/{num}/{slug}
  slug          text not null,
  title         text not null,
  brand         text,
  image_url     text,
  aisle         text not null,
  shelf         text not null,
  size_label    text,
  vendors       text not null,             -- JSON array of store slugs with the item in stock
  n_stores      integer not null,
  best_price    real not null,
  best_vendor   text not null,
  max_price     real not null,
  saving        real not null,
  saving_pct    real not null,
  unit_price    real,
  unit          text,
  sale_pct      real not null,
  sale_vendor   text,
  drop_pct      real not null,
  drop_amount   real,
  drop_vendor   text,
  drop_at       text,
  rise_pct      real not null,
  rise_at       text,
  offers        text not null,             -- JSON array of offers
  gap_score     real not null,
  sale_score    real not null,
  drop_score    real not null,
  first_seen_at text,
  nb_any        text,                      -- JSON array of neighbourhood ids (1+ store delivers)
  nb_multi      text,                      -- JSON array of neighbourhood ids (2+ stores deliver)
  content_hash  text not null
);

create unique index catalog_num on catalog (num);
create index catalog_shelf on catalog (shelf, n_stores desc);
create index catalog_aisle on catalog (aisle, shelf);
create index catalog_gap on catalog (gap_score desc) where gap_score > 0;
create index catalog_sale on catalog (sale_score desc) where sale_score > 0;
create index catalog_drop on catalog (drop_score desc) where drop_score > 0;
create index catalog_recommended on catalog (n_stores desc, gap_score desc, sale_score desc, key);

-- Every listed product's public number → its catalog item, so links to any member of a group work.
create table product_groups (
  num integer primary key,
  key text not null
);

-- Change-only price history (ids from Supabase's price_history; synced by id).
create table price_history (
  id         integer primary key,
  product_id text not null,
  price      real not null,
  scraped_at text not null
);

create index price_history_product on price_history (product_id, scraped_at);

create table site_stats (
  key   text primary key,                  -- overview, stores, freshness
  value text not null
);

create table neighbourhoods (
  id      integer primary key,
  slug    text not null unique,
  name    text not null,
  name_ar text,
  zone    text,
  lat     real not null,
  lon     real not null
);

-- Which branches of each store deliver to each neighbourhood (mask as text: bits go past 2^31).
create table coverage (
  neighbourhood text not null,             -- neighbourhood slug
  vendor        text not null,             -- store slug
  branch_mask   text not null,
  primary key (neighbourhood, vendor)
);
