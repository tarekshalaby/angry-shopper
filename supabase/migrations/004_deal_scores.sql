-- Ranking scores so the best deals for a grocery shopper sort first.

alter table catalog
    add column gap_score  numeric(8, 2) not null default 0,
    add column sale_score numeric(8, 2) not null default 0,
    add column drop_score numeric(8, 2) not null default 0;

create index catalog_gap_score_idx  on catalog (gap_score desc)  where gap_score > 0;
create index catalog_sale_score_idx on catalog (sale_score desc) where sale_score > 0;
create index catalog_drop_score_idx on catalog (drop_score desc) where drop_score > 0;
