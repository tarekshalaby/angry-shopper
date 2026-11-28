-- Migration 004: support for direct-website scrapers (Metro, Spinneys, etc.)
--
-- Adds:
--   products.source      — 'talabat' | 'metro-direct' | 'spinneys-direct' etc.
--   products.external_id — the website's own numeric/string product ID
--   A "Metro Thawra Website" branch for Metro-direct products

ALTER TABLE products
  ADD COLUMN IF NOT EXISTS source      text NOT NULL DEFAULT 'talabat',
  ADD COLUMN IF NOT EXISTS external_id text;

-- Fast dedup lookup: (vendor_id, source, external_id) → existing product
CREATE UNIQUE INDEX IF NOT EXISTS idx_products_direct
  ON products (vendor_id, source, external_id)
  WHERE external_id IS NOT NULL;

-- Metro-direct branch (no Talabat IDs — talabat_branch_id used as a marker)
INSERT INTO branches (id, vendor_id, name, talabat_branch_id, branch_slug)
SELECT
    gen_random_uuid(),
    v.id,
    'Metro Thawra Website',
    'metro-direct',
    'metro-thawra-website'
FROM vendors v
WHERE v.slug = 'metro'
ON CONFLICT DO NOTHING;
