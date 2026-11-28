-- Product groups: every product in a linked cluster shares group_id (set by link_products.py).

alter table products add column group_id uuid;
create index products_group_idx on products (group_id) where group_id is not null;

-- Replaces all group assignments. Called by the linker via RPC.
create or replace function set_product_groups(groups jsonb, reset boolean default false)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
    if reset then
        update products set group_id = null where group_id is not null;
    end if;
    update products p
       set group_id = (g ->> 'g')::uuid
      from jsonb_array_elements(groups) g
     where p.id = (g ->> 'id')::uuid;
end;
$$;

revoke execute on function set_product_groups(jsonb, boolean) from public, anon, authenticated;

-- One row per comparable item (a group, or a lone product), using current prices only.
create view group_summary with (security_invoker = true) as
select
    coalesce(p.group_id, p.id)                          as group_id,
    count(distinct p.vendor_id)                         as n_stores,
    min(lp.price)                                       as min_price,
    max(lp.price)                                       as max_price,
    max(lp.price) - min(lp.price)                       as saving,
    round((1 - min(lp.price) / max(lp.price)) * 100, 1) as saving_pct,
    max(lp.discount_pct)                                as max_discount_pct,
    mode() within group (order by p.category)           as category
from products p
join latest_prices lp on lp.product_id = p.id
group by 1;
