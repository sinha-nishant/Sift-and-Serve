-- Revision notes (#47; spec §4.3, §6 Review): the Author's saved instructions for one Revision
-- level ("don't tell them to sift the flour"). An instruction given with a Rewrite is saved here;
-- every later rewrite of that level sends all of the level's notes, in the order they were
-- added. The Author can edit or remove each one.
--
-- They belong to the Recipe, not to a content row: they are kept across later edits, new
-- Working copies and Publishes.
--
-- As before: row-level security on, no policies, nothing granted to `anon` or `authenticated`.

create table public.revision_notes (
  id bigint generated always as identity primary key,
  recipe_id bigint not null references public.recipes (id) on delete cascade,
  level public.expertise_level not null check (level <> 'hobbyist'),
  text text not null check (btrim(text) <> '' and char_length(text) <= 1000),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index revision_notes_recipe_level on public.revision_notes (recipe_id, level, id);

alter table public.revision_notes enable row level security;

revoke all on table public.revision_notes from anon, authenticated;
