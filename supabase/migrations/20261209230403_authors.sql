-- Several Authors (spec §17, ADR 0002): who owns each Recipe, who may sign in to the Kitchen,
-- and what the Admin's moderation, Invitations, Waitlist requests and the monthly Processing
-- allowance need.
--
-- `user_id`s are Supabase Auth users' ids, taken from verified tokens; there is no foreign key
-- to `auth.users`, so the app's tables never depend on Supabase's own schema.
--
-- As before: row-level security on, no policies, nothing granted to `anon` or `authenticated`.

create table public.authors (
  user_id uuid primary key,
  -- The name Readers see on the Author's Recipes and cards.
  byline text not null check (btrim(byline) <> '' and char_length(byline) <= 60),
  -- The site owner: can change any Recipe, signs in with TOTP, has no Processing allowance.
  is_admin boolean not null default false,
  -- Set when the Admin removes the Author: they can't use the Kitchen any more.
  removed_at timestamptz,
  created_at timestamptz not null default now(),
  constraint authors_admin_is_never_removed check (not (is_admin and removed_at is not null))
);

-- At most one Admin.
create unique index authors_one_admin on public.authors (is_admin) where is_admin;

-- The Admin is the one user with a verified TOTP factor (v1's only user, who signed in with
-- TOTP). A database with Recipes and no such user can't say who owns them: stop.
do $$
declare
  admins uuid[];
begin
  select array_agg(distinct user_id) into admins
  from auth.mfa_factors
  where status = 'verified';

  if coalesce(array_length(admins, 1), 0) = 1 then
    insert into public.authors (user_id, byline, is_admin) values (admins[1], 'Nishant Sinha', true);
  elsif exists (select 1 from public.recipes) then
    raise exception 'authors: expected exactly one user with a verified TOTP factor to own the existing Recipes, found %',
      coalesce(array_length(admins, 1), 0);
  end if;
end
$$;

alter table public.recipes
  add column author_id uuid references public.authors (user_id) on delete restrict,
  -- Set when the Admin Unpublishes another Author's Recipe: its Author can't make it live again
  -- until the Admin releases it.
  add column locked_at timestamptz,
  -- Set when the Admin changes another Author's working copy; cleared when it is published or
  -- discarded.
  add column admin_changed_at timestamptz;

update public.recipes set author_id = (select user_id from public.authors where is_admin);

alter table public.recipes alter column author_id set not null;

create index recipes_author_id_idx on public.recipes (author_id);

-- Who published each Milestone: its Recipe's Author or the Admin.
alter table public.recipe_milestones
  add column published_by uuid references public.authors (user_id) on delete restrict;

update public.recipe_milestones m
set published_by = r.author_id
from public.recipes r
where r.id = m.recipe_id;

-- The Admin's offer of an account to an email address. `user_id` is the Supabase user the
-- invite created; the Author's row is made on their first request after setting a password.
create table public.invitations (
  id bigint generated always as identity primary key,
  email text not null check (email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  byline text not null check (btrim(byline) <> '' and char_length(byline) <= 60),
  user_id uuid,
  invited_at timestamptz not null default now(),
  accepted_at timestamptz,
  revoked_at timestamptz,
  constraint invitations_accepted_or_revoked check (accepted_at is null or revoked_at is null)
);

-- One open Invitation per address.
create unique index invitations_one_open_per_email on public.invitations (lower(email))
  where accepted_at is null and revoked_at is null;

-- A visitor's ask to become an Author. No account until the Admin approves it.
create table public.waitlist_requests (
  id bigint generated always as identity primary key,
  email text not null check (email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  name text not null check (btrim(name) <> '' and char_length(name) <= 60),
  requested_at timestamptz not null default now(),
  decided_at timestamptz,
  approved boolean,
  constraint waitlist_requests_decided_together check ((decided_at is null) = (approved is null))
);

-- Each Processing run an Author starts; the allowance counts this month's.
create table public.processing_runs (
  id bigint generated always as identity primary key,
  author_id uuid not null references public.authors (user_id) on delete restrict,
  recipe_id bigint not null references public.recipes (id) on delete restrict,
  started_at timestamptz not null default now()
);

create index processing_runs_author_started_idx on public.processing_runs (author_id, started_at);

alter table public.authors enable row level security;
alter table public.invitations enable row level security;
alter table public.waitlist_requests enable row level security;
alter table public.processing_runs enable row level security;

revoke all on table public.authors from anon, authenticated;
revoke all on table public.invitations from anon, authenticated;
revoke all on table public.waitlist_requests from anon, authenticated;
revoke all on table public.processing_runs from anon, authenticated;
