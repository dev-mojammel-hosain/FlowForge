-- R02 · Capacity floors and the reservation lifecycle.
--
-- Forward-only. It raises undersized reserves to their stated minima, preserves
-- any larger custom reserve, and never changes a configured quota, an existing
-- asset or a byte on disk. The API measures a shared physical device once; these
-- functions only keep the row-level accounting exact and settle expired capacity.

update app.volumes
   set usable_reserve_bytes = 1006632960
 where id = 'local' and workload = 'media' and usable_reserve_bytes < 1006632960;

update app.volumes
   set usable_reserve_bytes = 2147483648
 where id = 'database' and workload = 'database' and usable_reserve_bytes < 2147483648;

-- Scratch work shares the host disk in this profile. Its counter exists so a
-- later capture batch can charge scratch allocations without inventing a table.
insert into app.volumes (id, physical_device, workload, usable_reserve_bytes)
values ('scratch', 'local-disk', 'scratch', 0)
on conflict (id) do nothing;

insert into app.storage_usage (volume, usable_bytes, reserved_bytes, used_bytes)
values ('scratch', 0, 0, 0)
on conflict (volume) do nothing;

alter table app.capacity_reservations
  add column if not exists fence_generation bigint not null default 1;

alter table app.capacity_reservations
  drop constraint if exists capacity_reservations_fence_generation_check;
alter table app.capacity_reservations
  add constraint capacity_reservations_fence_generation_check check (fence_generation >= 1);

-- Installation-wide commitments per volume: the reserved total and how much of
-- it is already materialized. Only aggregates leave this function, so it can stay
-- definer-owned and still keep row level security intact.
create or replace function app.capacity_commitments(p_volume text)
returns table (reserved_bytes bigint, materialized_bytes bigint)
language sql
security definer
set search_path = pg_catalog, app
as $$
  select
    coalesce((
      select sum(r.reserved_bytes) from app.capacity_reservations r
      where r.volume = p_volume and r.state = 'active'
    ), 0)::bigint,
    coalesce((
      select sum(p.length_bytes)
      from app.media_parts p
      join app.capacity_reservations r
        on r.asset_id = p.asset_id and r.workspace_id = p.workspace_id
      where r.volume = p_volume and r.state = 'active'
    ), 0)::bigint;
$$;

-- Bounded expiry: release only the unspent remainder once, move already
-- materialized orphan bytes into used_bytes for later reconciliation, and never
-- touch a source file. A live writer renews its reservation in database time.
create or replace function app.sweep_expired_reservations(p_limit integer default 50)
returns table (expired_count integer, released_bytes bigint, materialized_bytes bigint)
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  r record;
  mat bigint;
  declared bigint;
  spent bigint;
  released bigint := 0;
  accounted bigint := 0;
  count_out integer := 0;
begin
  perform pg_advisory_xact_lock(hashtext('flowforge:volume:' || v.id))
    from app.volumes v order by v.id;
  for r in
    select id, volume, asset_id, workspace_id, reserved_bytes
    from app.capacity_reservations
    where state = 'active' and expires_at < now()
    order by expires_at
    limit greatest(coalesce(p_limit, 50), 0)
    for update skip locked
  loop
    select coalesce(sum(p.length_bytes), 0), coalesce(max(a.declared_bytes), r.reserved_bytes)
      into mat, declared
    from app.media_parts p
    join app.assets a on a.id = p.asset_id and a.workspace_id = p.workspace_id
    where p.asset_id = r.asset_id and p.workspace_id = r.workspace_id;
    -- declared - reserved is what an earlier settlement already moved to used.
    spent := least(
      greatest(mat - greatest(declared - r.reserved_bytes, 0), 0),
      r.reserved_bytes
    );
    update app.capacity_reservations
       set state = 'expired', updated_at = now()
     where id = r.id and state = 'active';
    if not found then
      continue;
    end if;
    update app.storage_usage
       set reserved_bytes = greatest(reserved_bytes - r.reserved_bytes, 0),
           used_bytes = used_bytes + spent,
           updated_at = now()
     where volume = r.volume;
    count_out := count_out + 1;
    released := released + (r.reserved_bytes - spent);
    accounted := accounted + spent;
  end loop;
  return query select count_out, released, accounted;
end;
$$;

revoke all on function app.capacity_commitments(text) from public;
revoke all on function app.sweep_expired_reservations(integer) from public;
grant execute on function app.capacity_commitments(text) to flowforge_api;
grant execute on function app.sweep_expired_reservations(integer) to flowforge_api;
