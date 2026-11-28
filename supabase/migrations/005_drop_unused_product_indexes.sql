-- Search and browsing read `catalog`; these indexes only slowed the daily product upserts
-- (the GIN trigram index made 500-row batches hit the statement timeout on Nano compute).

drop index if exists products_title_trgm_idx;
drop index if exists products_category_idx;
