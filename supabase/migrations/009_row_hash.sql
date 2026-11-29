-- Short fingerprint of the fields a scrape compares, so scrapers can tell what changed
-- by downloading 16 characters per product instead of the whole row (Supabase egress).
-- scraper/store_db.py:row_hash computes the same value in Python; keep the two in sync.

alter table products add column row_hash text generated always as (
    left(md5(
           coalesce(title, '')                 || E'\x1f' ||
           coalesce(barcode, '')               || E'\x1f' ||
           coalesce(brand, '')                 || E'\x1f' ||
           coalesce(category, '')              || E'\x1f' ||
           coalesce(subcategory, '')           || E'\x1f' ||
           coalesce(url, '')                   || E'\x1f' ||
           coalesce(image_url, '')             || E'\x1f' ||
           coalesce(price::text, '')           || E'\x1f' ||
           coalesce(original_price::text, '')  || E'\x1f' ||
           in_stock::text
    ), 16)
) stored;
