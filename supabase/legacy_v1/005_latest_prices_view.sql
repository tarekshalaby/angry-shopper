-- Efficient view: most recent price for each product
CREATE OR REPLACE VIEW latest_prices AS
SELECT DISTINCT ON (product_id)
  product_id,
  vendor_id,
  price,
  original_price,
  discount_pct,
  scraped_at,
  run_id
FROM price_history
ORDER BY product_id, scraped_at DESC;

-- Second-most-recent price per product (for change detection)
CREATE OR REPLACE VIEW previous_prices AS
SELECT product_id, price, scraped_at
FROM (
  SELECT
    product_id,
    price,
    scraped_at,
    ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY scraped_at DESC) AS rn
  FROM price_history
) t
WHERE rn = 2;
