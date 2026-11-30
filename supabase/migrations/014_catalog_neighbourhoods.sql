-- Where each catalog item can actually be ordered, so the site can filter by the shopper's
-- neighbourhood in the database (paging and counts stay right). build_catalog.py fills both
-- from products.branch_mask and coverage:
--   nb_any    neighbourhood ids where at least one store has the item
--   nb_multi  neighbourhood ids where at least two stores have it (price comparisons)
-- Stores without branch data count as available everywhere they have the item in stock.

alter table neighbourhoods add column if not exists id smallint unique;

alter table catalog add column if not exists nb_any smallint[];
alter table catalog add column if not exists nb_multi smallint[];

create index if not exists catalog_nb_any on catalog using gin (nb_any);
create index if not exists catalog_nb_multi on catalog using gin (nb_multi);
