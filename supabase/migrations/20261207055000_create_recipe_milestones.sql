-- Milestones (#50): a saved copy of a Recipe exactly as it was at one Publish that changed it
-- (spec §3 Milestones, §7). Numbered per Recipe from 1, with the Publish's date.
--
-- `content` is the whole Recipe as FastAPI reads it at that Publish: the Hobbyist content, both
-- Revisions, every scale and the Author's overrides, the Equipment, the photo reference and the
-- Category, stored by id (so a renamed Category shows its new name, and a restore never undoes
-- a rename). A restore writes it back as pending changes; nothing here is ever live.
--
-- As before: row-level security on, no policies, nothing granted to `anon` or `authenticated`.

create table public.recipe_milestones (
  id bigint generated always as identity primary key,
  recipe_id bigint not null references public.recipes (id) on delete restrict,
  number integer not null check (number >= 1),
  published_at timestamptz not null default now(),
  content jsonb not null check (jsonb_typeof(content) = 'object'),
  unique (recipe_id, number)
);

alter table public.recipe_milestones enable row level security;

revoke all on table public.recipe_milestones from anon, authenticated;
