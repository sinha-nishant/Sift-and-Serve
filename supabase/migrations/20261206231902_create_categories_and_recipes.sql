-- Categories and the core of the Recipe table (spec §3). Later slices add their own tables
-- and columns in new migrations; never edit a migration once it has been applied.
--
-- Every read and write goes through FastAPI, which connects as `postgres` (spec §2). The
-- browser never uses Supabase's data API, so `anon` and `authenticated` get nothing:
-- row-level security is on with no policies, and their table privileges are revoked.

-- Tables, sequences and functions that `postgres` creates in public from here on are not
-- granted to the data API roles (Supabase grants them by default).
alter default privileges for role postgres in schema public
  revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public
  revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public
  revoke all on functions from anon, authenticated;

-- The one grouping a Recipe belongs to on the home page. The Author grows the list and can
-- rename one; none is ever removed.
create table public.categories (
  id bigint generated always as identity primary key,
  name text not null check (btrim(name) <> ''),
  created_at timestamptz not null default now()
);

-- "Cookies" and "cookies" are the same Category.
create unique index categories_name_key on public.categories (lower(name));

-- draft -> published <-> unpublished -> archived, and draft <-> archived (CONTEXT.md).
create type public.recipe_state as enum ('draft', 'published', 'unpublished', 'archived');

create table public.recipes (
  id bigint generated always as identity primary key,
  title text not null check (btrim(title) <> ''),
  -- Permanent once published. Unique across every Recipe in every state, so a slug is never
  -- reused, even by an archived Recipe. Lowercase words joined by single hyphens.
  slug text not null unique check (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  state public.recipe_state not null default 'draft',
  -- Null until the Author picks one (AI proposes it during Processing).
  category_id bigint references public.categories (id) on delete restrict,
  -- Set once, at the first Publish; kept through unpublishing, archiving and unarchiving.
  first_published_at timestamptz,
  created_at timestamptz not null default now(),
  -- A published or unpublished Recipe has been published at least once. (A draft or archived
  -- one may or may not have been.)
  constraint recipes_published_has_first_published_at
    check (state not in ('published', 'unpublished') or first_published_at is not null)
);

create index recipes_category_id_idx on public.recipes (category_id);

-- Row-level security on, no policies: only FastAPI's `postgres` role (which bypasses RLS)
-- reads and writes.
alter table public.categories enable row level security;
alter table public.recipes enable row level security;

revoke all on table public.categories from anon, authenticated;
revoke all on table public.recipes from anon, authenticated;
