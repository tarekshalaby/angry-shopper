-- Every daily run rewrites each product (last_seen_at) and catalog row. Leave room on each
-- page so those become in-place (HOT) updates instead of dead rows the free tier can't vacuum
-- fast enough, and skip attribute updates that change nothing.

alter table products set (fillfactor = 80);
alter table catalog  set (fillfactor = 80);

create or replace function set_product_attrs(rows jsonb)
returns void
language sql
security definer
set search_path = public
as $$
    update products p
       set aisle      = r.aisle,
           shelf      = r.shelf,
           size_qty   = r.size_qty,
           size_unit  = r.size_unit,
           pack_count = coalesce(r.pack_count, 1),
           group_id   = r.group_id
      from jsonb_to_recordset(rows) as r(
           id uuid, aisle text, shelf text, size_qty numeric, size_unit text,
           pack_count int, group_id uuid)
     where p.id = r.id
       and (p.aisle, p.shelf, p.size_qty, p.size_unit, p.pack_count, p.group_id)
           is distinct from
           (r.aisle, r.shelf, r.size_qty, r.size_unit, coalesce(r.pack_count, 1), r.group_id);
$$;

revoke execute on function set_product_attrs(jsonb) from public, anon, authenticated;
