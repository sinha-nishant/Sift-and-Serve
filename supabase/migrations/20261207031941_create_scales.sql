-- Scales (spec §3 Scales, §5 Scaling; #48): every number a Reader sees at ½×, 1× and 2×,
-- computed by arithmetic in FastAPI (api/src/recipes_api/scaling.py) and stored. The computed
-- rows are rewritten after every edit; the Author's overrides live in their own table, so a
-- recompute (or a new Processing run) keeps them.
--
-- Every table hangs off a content row (a Working copy, later the live content), like the rest
-- of a Recipe's content. Row-level security on, no policies, nothing granted to `anon` or
-- `authenticated`: only FastAPI (as `postgres`) reads and writes.

-- ---------- computed: one row per content and scale ----------

create table public.recipe_scales (
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  factor numeric not null check (factor in (0.5, 1, 2)),
  available boolean not null,
  -- Why the scale is unavailable ("No standard pan fits half this recipe"); '' when available.
  unavailable_reason text not null default '',
  -- The pan changed and the Author hasn't overridden this scale.
  untested_warning boolean not null default false,
  -- Opens the Method when the scale uses two pans ("Divide the batter evenly between the two
  -- pans."); generated, never AI.
  opening_note text not null default '',
  -- The Yield at this scale (null while the Recipe's Yield is missing).
  yield_min numeric check (yield_min > 0),
  yield_max numeric,
  -- The bake time and oven temperature at this scale, overrides applied.
  bake_min numeric,
  bake_max numeric,
  oven_temperature numeric,
  -- What an override replaces at this scale, before any override: the computed pan in words,
  -- the bake time and the oven temperature (scaling.Overridable).
  computed_pan text not null,
  base_bake_min numeric,
  base_bake_max numeric,
  base_oven_temperature numeric,
  -- Overrides whose replaced value has changed since the Author set them: pan, bake_time,
  -- oven_temperature.
  stale_overrides text[] not null default '{}',
  updated_at timestamptz not null default now(),
  primary key (content_id, factor),
  check (available = (unavailable_reason = '')),
  check (yield_max is null or yield_max > yield_min),
  check ((bake_min is null) = (bake_max is null) and (bake_max is null or bake_max >= bake_min))
);

-- An Ingredient line's measures at each scale. A measure with no row at a scale isn't shown
-- there (under ¼ cup a line shows spoons only, no grams).
create table public.scale_measures (
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  measure_id bigint not null references public.ingredient_measures (id) on delete cascade,
  factor numeric not null check (factor in (0.5, 1, 2)),
  min numeric not null check (min > 0),
  max numeric,
  unit text not null,
  unit_plural text not null,
  -- On a fractional egg count: "whisk 2, use 75 g".
  hint text not null default '',
  primary key (measure_id, factor),
  check (max is null or max > min)
);

create index scale_measures_content_idx on public.scale_measures (content_id);

-- References at each scale: a value Reference (scaled or fixed amount, size, temperature,
-- duration) has one row with no measure kind; an ingredient Reference to part of a line has
-- one row per measure kind shown. An ingredient Reference to the whole line has none.
create table public.scale_references (
  id bigint generated always as identity primary key,
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  reference_id bigint not null references public.recipe_references (id) on delete cascade,
  factor numeric not null check (factor in (0.5, 1, 2)),
  measure_kind public.measure_kind,
  min numeric not null check (min >= 0),
  max numeric,
  unit text not null default '',
  unit_plural text not null default '',
  convection numeric,
  check (max is null or max > min)
);

create unique index scale_references_one_per_kind
  on public.scale_references (reference_id, factor, measure_kind) nulls not distinct;
create index scale_references_content_idx on public.scale_references (content_id);

-- A Recipe's Equipment at each scale. The Base pan's row is the scale's pan: it may be another
-- item of the same family (a square 8×8 doubles to a rectangular 9×13), or two of the original.
-- Count-based items multiply; other items stay.
create table public.scale_equipment (
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  recipe_equipment_id bigint not null references public.recipe_equipment (id) on delete cascade,
  factor numeric not null check (factor in (0.5, 1, 2)),
  equipment_id bigint not null references public.equipment (id) on delete restrict,
  size text not null default '',
  count integer not null check (count >= 1),
  -- A counted pan only partly filled: "6 cups of a 12-cup tin".
  cups_used integer check (cups_used >= 1),
  primary key (recipe_equipment_id, factor)
);

create index scale_equipment_content_idx on public.scale_equipment (content_id);

-- ---------- the Author's overrides, per scale (½× and 2× only) ----------

create table public.scale_overrides (
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  factor numeric not null check (factor in (0.5, 2)),
  pan_equipment_id bigint references public.equipment (id) on delete restrict,
  pan_size text not null default '',
  pan_count integer check (pan_count in (1, 2)),
  bake_min numeric check (bake_min > 0),
  bake_max numeric,
  -- °F, like every stored temperature.
  oven_temperature numeric check (oven_temperature > 0),
  -- What they replaced when the Author set them (scaling.Overridable); a change since flags them.
  was_pan text not null,
  was_bake_min numeric,
  was_bake_max numeric,
  was_oven_temperature numeric,
  updated_at timestamptz not null default now(),
  primary key (content_id, factor),
  check ((pan_equipment_id is null) = (pan_count is null)),
  check ((bake_min is null) = (bake_max is null) and (bake_max is null or bake_max >= bake_min)),
  -- A row only while something is overridden.
  check (pan_equipment_id is not null or bake_min is not null or oven_temperature is not null)
);

-- ---------- Row-level security: on, no policies ----------

alter table public.recipe_scales enable row level security;
alter table public.scale_measures enable row level security;
alter table public.scale_references enable row level security;
alter table public.scale_equipment enable row level security;
alter table public.scale_overrides enable row level security;

revoke all on table public.recipe_scales from anon, authenticated;
revoke all on table public.scale_measures from anon, authenticated;
revoke all on table public.scale_references from anon, authenticated;
revoke all on table public.scale_equipment from anon, authenticated;
revoke all on table public.scale_overrides from anon, authenticated;
