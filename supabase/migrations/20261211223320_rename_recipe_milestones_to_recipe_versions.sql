-- Milestones are now called Versions (CONTEXT.md, 2026-12-11): a saved copy of a Recipe at each
-- Publish that changed it. The table, its identity sequence and its constraints (with the
-- indexes behind them) take the new name. Columns keep theirs: none of them says milestone.
-- Row-level security, its lack of policies and the revoked grants move with the table.
--
-- The previous release still reads and writes `recipe_milestones` between this migration and its
-- restart (ops/README.md: migrations stay compatible with the previous commit). A plain view with
-- the old name keeps it working: it is automatically updatable, so its inserts land in
-- `recipe_versions` with that table's defaults. Nothing in this release uses it; a later
-- migration drops it once this release is live.

alter table public.recipe_milestones rename to recipe_versions;

alter sequence public.recipe_milestones_id_seq rename to recipe_versions_id_seq;

do $$
declare
  c record;
begin
  for c in
    select conname from pg_constraint
    where conrelid = 'public.recipe_versions'::regclass and conname like 'recipe\_milestones\_%'
  loop
    execute format(
      'alter table public.recipe_versions rename constraint %I to %I',
      c.conname, replace(c.conname, 'recipe_milestones_', 'recipe_versions_')
    );
  end loop;
end
$$;

create view public.recipe_milestones with (security_invoker = true) as
  select id, recipe_id, number, published_at, content, published_by from public.recipe_versions;

revoke all on table public.recipe_milestones from anon, authenticated;
