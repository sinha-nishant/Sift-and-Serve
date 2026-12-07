-- Revisions (#46): the Beginner and Expert rewordings of a Recipe's Method (spec §3 Method, §4.3).
-- Their Steps live in `method_steps` with level 'beginner' or 'expert'. These tables add what
-- else a Revision keeps:
--
--   - `recipe_references.added_by_level`: Beginner may add new duration and size References (a
--     cue like "rest about 5 minutes"). They share the content's numbering, so Step text keeps
--     plain `{rN}` placeholders, and are marked so the Hobbyist checks don't count them unused.
--   - `method_revisions`: one row per written Revision, with a hash of the Hobbyist Method it was
--     written from. When the Hobbyist Steps change, the hashes differ: the Revision is stale.
--   - `revision_sources`: the pages Beginner's tips drew on, for its Sources line.
--
-- As before: row-level security on, no policies, nothing granted to `anon` or `authenticated`.

alter table public.recipe_references add column added_by_level public.expertise_level;

alter table public.recipe_references
  add constraint recipe_references_added_by_beginner check (
    added_by_level is null or (added_by_level = 'beginner' and kind in ('duration', 'size'))
  );

create table public.method_revisions (
  content_id bigint not null references public.recipe_contents (id) on delete cascade,
  level public.expertise_level not null check (level <> 'hobbyist'),
  -- sha256 of the Hobbyist Steps (text and Sub-steps) the Revision was written from.
  hobbyist_hash text not null check (hobbyist_hash ~ '^[0-9a-f]{64}$'),
  written_at timestamptz not null default now(),
  primary key (content_id, level)
);

create table public.revision_sources (
  id bigint generated always as identity primary key,
  content_id bigint not null,
  level public.expertise_level not null check (level = 'beginner'),
  position integer not null check (position >= 1),
  url text not null check (url ~ '^https?://'),
  title text not null default '',
  unique (content_id, level, position),
  foreign key (content_id, level)
    references public.method_revisions (content_id, level) on delete cascade
);

alter table public.method_revisions enable row level security;
alter table public.revision_sources enable row level security;

revoke all on table public.method_revisions from anon, authenticated;
revoke all on table public.revision_sources from anon, authenticated;
