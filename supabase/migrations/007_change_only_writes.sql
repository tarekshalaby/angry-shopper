-- Daily runs used to rewrite every product and catalog row, which exhausts the free tier's
-- disk I/O budget. Now only changed rows are written:
--   products.delisted_at — set when a store stops listing a product (replaces daily last_seen_at)
--   catalog.content_hash — rows are only upserted when their content changed

alter table products add column delisted_at timestamptz;
alter table catalog  add column content_hash text;

create index products_listed_idx on products (vendor_id) where delisted_at is null;
