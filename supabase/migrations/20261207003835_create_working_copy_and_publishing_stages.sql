-- The structured content of a Recipe and its Publishing stages (spec §3), landed with Processing
-- (#41). Normalized: every number a Reader sees is a column, never computed in the browser.
--
-- A Recipe's content lives in `recipe_contents`, one row per role: its Working copy (the whole
-- content of a draft, or the pending changes of a published Recipe) and, from the first
-- Publish, its live content. Every child table hangs off a content row, so a Publish can copy a
-- Working copy to live without renumbering References: Step text holds `{rN}` placeholders, and
-- N is `recipe_references.ref_number`, unique within one content row.
--
-- As in the first migration: row-level security on, no policies, nothing granted to `anon` or
-- `authenticated`. Only FastAPI (as `postgres`) reads and writes.

-- ---------- Equipment: the predefined list (spec §3) ----------

-- A shaped pan (scales by area), a counted pan or item (a muffin tin, sized in cups), or another
-- tool.
create type public.equipment_type as enum ('shaped_pan', 'counted', 'other');

create table public.equipment (
  id bigint generated always as identity primary key,
  name text not null check (btrim(name) <> ''),
  type public.equipment_type not null,
  -- The Standard pan sizes this item comes in (empty: any size, or no size).
  standard_sizes text[] not null default '{}',
  created_at timestamptz not null default now()
);

create unique index equipment_name_key on public.equipment (lower(name));

-- The Standard pans (a cookie or baking sheet is the half sheet pan), the other pans, and the
-- tools. A dough hook, knives, bowls, pots and whisks are plain words, never Equipment.
insert into public.equipment (name, type, standard_sizes) values
  ('square pan', 'shaped_pan', '{8x8,9x9}'),
  ('rectangular pan', 'shaped_pan', '{9x13}'),
  ('half sheet pan', 'shaped_pan', '{13x18}'),
  ('round pan', 'shaped_pan', '{8 inch,9 inch}'),
  ('loaf pan', 'shaped_pan', '{9x5}'),
  ('bundt pan', 'shaped_pan', '{}'),
  ('tube pan', 'shaped_pan', '{}'),
  ('springform pan', 'shaped_pan', '{}'),
  ('muffin tin', 'counted', '{}'),
  ('food scale', 'other', '{}'),
  ('stand mixer', 'other', '{}'),
  ('hand mixer', 'other', '{}'),
  ('food processor', 'other', '{}'),
  ('food thermometer', 'other', '{}'),
  ('sieve', 'other', '{}'),
  ('cooling rack', 'other', '{}'),
  ('parchment paper', 'other', '{}'),
  ('rolling pin', 'other', '{}'),
  ('pastry brush', 'other', '{}');

-- ---------- A Recipe's content: the Working copy, and later the live content ----------

create type public.content_role as enum ('working_copy', 'live');
create type public.yield_kind as enum ('pieces', 'servings', 'amount', 'whole_items');

create table public.recipe_contents (
  id bigint generated always as identity primary key,
  recipe_id bigint not null references public.recipes (id) on delete restrict,
  role public.content_role not null,
  -- The text the Author pasted (Working copy only); Processing reads it.
  pasted_text text check (role = 'working_copy' or pasted_text is null),
  title text not null check (btrim(title) <> ''),
  -- Exactly as the Author wrote it, never touched by AI; '' when there is none.
  headnote text not null default '',
  -- Yield: a quantity and a unit word with its plural. All null while it is missing (a Must fix).
  yield_quantity numeric check (yield_quantity > 0),
  yield_unit text,
  yield_unit_plural text,
  yield_kind public.yield_kind,
  constraint recipe_contents_yield_complete check (
    (yield_quantity is null and yield_unit is null and yield_unit_plural is null and yield_kind is null)
    or (yield_quantity is not null and btrim(yield_unit) <> '' and btrim(yield_unit_plural) <> ''
        and yield_kind is not null)
  ),
  -- One Category from the list, or a new one Processing proposed (it joins the list at Publish).
  category_id bigint references public.categories (id) on delete restrict,
  proposed_category text check (btrim(proposed_category) <> ''),
  constraint recipe_contents_one_category check (category_id is null or proposed_category is null),
  -- Frosting, ganache, sauces: no Base pan, and Scaling skips the pan.
  no_pan boolean not null default false,
  -- Tools the Recipe needs that aren't on the Equipment list (a Check item, "Add to list").
  unlisted_equipment text[] not null default '{}',
  -- Anything else Processing says the Author must supply.
  missing_notes text[] not null default '{}',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint recipe_contents_one_per_role unique (recipe_id, role)
);

-- Times: each a min-max in minutes. Proof, chill and rest are passive.
create type public.time_kind as enum ('prep', 'bake', 'rest', 'proof', 'chill');

create table public.recipe_times (
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  kind public.time_kind not null,
  min_minutes numeric not null check (min_minutes >= 0),
  max_minutes numeric not null,
  primary key (content_id, kind),
  check (max_minutes >= min_minutes)
);

-- A Recipe's Equipment, with an optional size. One item may be the Base pan.
create table public.recipe_equipment (
  id bigint generated always as identity primary key,
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  equipment_id bigint not null references public.equipment (id) on delete restrict,
  position integer not null check (position >= 1),
  size text not null default '',
  is_base_pan boolean not null default false,
  -- When no pan was named, Processing proposes the Base pan (its reason) and adds a Reference to
  -- it in the first oven Step (the added words). Both are Check items; '' otherwise.
  base_pan_proposed_reason text not null default '',
  base_pan_added_words text not null default '',
  unique (content_id, position),
  check (is_base_pan or (base_pan_proposed_reason = '' and base_pan_added_words = ''))
);

create unique index recipe_equipment_one_base_pan
  on public.recipe_equipment (content_id) where is_base_pan;

-- Ingredient groups, ordered. A simple Recipe has one unnamed ('') group.
create table public.ingredient_groups (
  id bigint generated always as identity primary key,
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  position integer not null check (position >= 1),
  name text not null default '',
  unique (content_id, position)
);

-- Ingredient lines. Notes hold `{rN}` placeholders like Steps, so their amounts scale. A line
-- with no measure has a short phrase instead ("to taste"), which never scales.
create table public.ingredient_lines (
  id bigint generated always as identity primary key,
  group_id bigint not null references public.ingredient_groups (id) on delete cascade,
  position integer not null check (position >= 1),
  item text not null check (btrim(item) <> ''),
  item_plural text not null check (btrim(item_plural) <> ''),
  brand text not null default '',
  prep_note text not null default '',
  substitution_note text not null default '',
  optional boolean not null default false,
  -- Poured and measured by volume: the weight lookups use it.
  liquid boolean not null default false,
  no_measure_phrase text not null default '',
  unique (group_id, position)
);

-- Measures: at most one each of weight (g), volume (tsp/tbsp/cup, never ml) and count (with a
-- plural unit), one marked primary. A range is a min with a max; max is null for one amount.
create type public.measure_kind as enum ('weight', 'volume', 'count');

create table public.ingredient_measures (
  id bigint generated always as identity primary key,
  line_id bigint not null references public.ingredient_lines (id) on delete cascade,
  kind public.measure_kind not null,
  min numeric not null check (min > 0),
  max numeric,
  unit text not null,
  unit_plural text not null,
  is_primary boolean not null default false,
  -- Where a looked-up weight or volume came from (weight lookups, #43); null when the Author
  -- wrote it.
  source text,
  unique (line_id, kind),
  check (max is null or max > min),
  check (kind <> 'weight' or (unit = 'g' and unit_plural = 'g')),
  check (kind <> 'volume' or unit in ('tsp', 'tbsp', 'cup')),
  check (kind <> 'count' or (btrim(unit) <> '' and btrim(unit_plural) <> ''))
);

create unique index ingredient_measures_one_primary
  on public.ingredient_measures (line_id) where is_primary;

-- The Method, per Expertise Level: Steps with at most one level of Sub-steps (two tables, so
-- deeper nesting can't be stored).
create type public.expertise_level as enum ('hobbyist', 'beginner', 'expert');

create table public.method_steps (
  id bigint generated always as identity primary key,
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  level public.expertise_level not null,
  position integer not null check (position >= 1),
  text text not null check (btrim(text) <> ''),
  -- An action Processing moved here from the ingredient list (the Author's words), a Check item.
  moved_from_ingredient_list text,
  unique (content_id, level, position)
);

create table public.method_substeps (
  id bigint generated always as identity primary key,
  step_id bigint not null references public.method_steps (id) on delete cascade,
  position integer not null check (position >= 1),
  text text not null check (btrim(text) <> ''),
  unique (step_id, position)
);

-- References: the flat table of structured values that `{rN}` placeholders render (spec §3).
--   ingredient: a whole Ingredient line (fraction 1) or a fraction of it
--   group, equipment: a name
--   temperature: °F, optional max and convection (°C is computed when a page is rendered)
--   duration: minutes
--   scaled_amount: scales by the factor ("9 buns", "(2 tbsp)"); unit '' means a count, which
--     rounds to whole numbers
--   fixed_amount: never scales (water for a double boiler); size: inches, never scales
create type public.reference_kind as enum (
  'ingredient', 'group', 'equipment', 'temperature', 'duration', 'scaled_amount',
  'fixed_amount', 'size'
);

create table public.recipe_references (
  id bigint generated always as identity primary key,
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  ref_number integer not null check (ref_number >= 1),
  kind public.reference_kind not null,
  ingredient_line_id bigint references public.ingredient_lines (id) on delete cascade,
  ingredient_group_id bigint references public.ingredient_groups (id) on delete cascade,
  recipe_equipment_id bigint references public.recipe_equipment (id) on delete cascade,
  fraction numeric,
  min numeric,
  max numeric,
  unit text not null default '',
  convection numeric,
  unique (content_id, ref_number),
  -- Each kind has exactly the fields it uses.
  check (
    case kind
      when 'ingredient' then ingredient_line_id is not null and fraction > 0 and fraction <= 1
      else ingredient_line_id is null and fraction is null
    end
  ),
  check ((kind = 'group') = (ingredient_group_id is not null)),
  check ((kind = 'equipment') = (recipe_equipment_id is not null)),
  check (
    case
      when kind in ('ingredient', 'group', 'equipment') then min is null and max is null
      else min is not null and min >= 0 and (max is null or max > min)
    end
  ),
  check ((kind = 'temperature') or convection is null),
  check (kind <> 'temperature' or unit = 'F'),
  check (kind <> 'duration' or unit = 'min'),
  check (kind <> 'size' or unit = 'inch')
);

create index recipe_references_line_idx on public.recipe_references (ingredient_line_id);
create index recipe_references_group_idx on public.recipe_references (ingredient_group_id);
create index recipe_references_equipment_idx on public.recipe_references (recipe_equipment_id);

-- ---------- Publishing stages (spec §3 Working copy, §6 Running and progress) ----------

create type public.publishing_stage_kind as enum ('processing', 'weight_lookups', 'beginner', 'expert');
create type public.stage_state as enum ('waiting', 'running', 'done', 'failed');

create table public.publishing_stages (
  id bigint generated always as identity primary key,
  recipe_id bigint not null references public.recipes (id) on delete restrict,
  stage public.publishing_stage_kind not null,
  state public.stage_state not null default 'waiting',
  started_at timestamptz,
  last_progress_at timestamptz,
  finished_at timestamptz,
  -- The latest progress batch: Haiku's summarized thinking, then counts (saved every 5 s).
  progress text not null default '',
  -- What the Author sees when the stage failed.
  error text,
  -- Checks still failing after the automatic retry (Check items).
  failed_checks text[] not null default '{}',
  updated_at timestamptz not null default now(),
  unique (recipe_id, stage),
  check ((state = 'failed') = (error is not null))
);

-- ---------- Row-level security: on, no policies ----------

alter table public.equipment enable row level security;
alter table public.recipe_contents enable row level security;
alter table public.recipe_times enable row level security;
alter table public.recipe_equipment enable row level security;
alter table public.ingredient_groups enable row level security;
alter table public.ingredient_lines enable row level security;
alter table public.ingredient_measures enable row level security;
alter table public.method_steps enable row level security;
alter table public.method_substeps enable row level security;
alter table public.recipe_references enable row level security;
alter table public.publishing_stages enable row level security;

revoke all on table public.equipment from anon, authenticated;
revoke all on table public.recipe_contents from anon, authenticated;
revoke all on table public.recipe_times from anon, authenticated;
revoke all on table public.recipe_equipment from anon, authenticated;
revoke all on table public.ingredient_groups from anon, authenticated;
revoke all on table public.ingredient_lines from anon, authenticated;
revoke all on table public.ingredient_measures from anon, authenticated;
revoke all on table public.method_steps from anon, authenticated;
revoke all on table public.method_substeps from anon, authenticated;
revoke all on table public.recipe_references from anon, authenticated;
revoke all on table public.publishing_stages from anon, authenticated;
