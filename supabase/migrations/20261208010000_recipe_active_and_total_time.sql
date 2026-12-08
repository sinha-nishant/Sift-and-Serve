-- A Recipe's times (the Author's request, 2026-12-08): just an active time and a total time, in
-- minutes, both the Author's to fill in during Review (null until then, a Must fix). Bake and cook
-- times and oven temperatures are no longer Recipe-level fields: they live only in the Steps, as
-- duration and temperature References.
--
-- Existing rows keep what Readers already see: each content row (Working copy and live) gets
-- the total of its old `recipe_times` (each at its longest) and the active time, the same total
-- without proof, chill and rest. A sum of 0 stays null, for the Author to fill in. Milestones'
-- saved copies are rewritten the same way, so the next Publish of unchanged content still
-- compares equal to its last Milestone.
--
-- `recipe_times` and `time_kind` stay for now, unused, so the previous release keeps working
-- while the deploy switches over (ops/README.md: migrations stay compatible with the previous
-- commit). A later migration drops them.

alter table public.recipe_contents
  add column active_minutes numeric check (active_minutes > 0),
  add column total_minutes numeric check (total_minutes > 0),
  add constraint recipe_contents_active_within_total check (active_minutes <= total_minutes);

update public.recipe_contents c
set total_minutes = nullif(t.total, 0),
    active_minutes = nullif(t.active, 0)
from (
  select content_id,
         sum(max_minutes) as total,
         sum(max_minutes) filter (where kind not in ('proof', 'chill', 'rest')) as active
  from public.recipe_times
  group by content_id
) t
where t.content_id = c.id;

update public.recipe_milestones m
set content = jsonb_set(
  m.content,
  '{recipe}',
  ((m.content -> 'recipe') - 'times') || jsonb_build_object(
    'total_minutes', (
      select nullif(sum((t ->> 'max_minutes')::numeric), 0)
      from jsonb_array_elements(m.content -> 'recipe' -> 'times') t
    ),
    'active_minutes', (
      select nullif(sum((t ->> 'max_minutes')::numeric), 0)
      from jsonb_array_elements(m.content -> 'recipe' -> 'times') t
      where t ->> 'kind' not in ('proof', 'chill', 'rest')
    )
  )
)
where jsonb_typeof(m.content -> 'recipe' -> 'times') = 'array';

comment on table public.recipe_times is
  'Unused since 20261208010000 (recipe_contents.active_minutes and total_minutes); to be dropped.';
