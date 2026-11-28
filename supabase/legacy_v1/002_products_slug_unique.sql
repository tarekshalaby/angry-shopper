-- Change products deduplication key from (sku, vendor_id) to (slug, vendor_id).
--
-- Rationale: the same physical product has different SKUs across vendors but
-- always shares the same slug (Talabat uses a master product catalog).
-- Using (slug, vendor_id) as the unique key enables correct cross-vendor
-- price comparison queries and prevents duplicate inserts when the same
-- product appears in multiple subcategories at the same vendor.

alter table products
    drop constraint if exists products_sku_vendor_id_key;

drop index if exists products_sku_vendor_idx;

alter table products
    add constraint products_slug_vendor_id_key unique (slug, vendor_id);

create index if not exists products_slug_vendor_idx
    on products (slug, vendor_id);
