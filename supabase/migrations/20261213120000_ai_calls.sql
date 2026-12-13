-- What each AI call used (docs/spec-v1.md §4, What AI calls use): one row per OpenRouter call
-- that got an answer or failed after it started, from every caller (Processing's stages, the
-- weight lookups, the Beginner and Expert Revisions and Beginner's research, the Demo, the
-- technique pass, Recipe chat). Written in the
-- background by the API (`ai_usage.py`), best effort, so the `max_tokens` limits can be sized
-- from real output counts.
--
-- No prompt, answer or person: only labels and numbers, and the Recipe a call was for. No foreign
-- key to `recipes`: a Recipe deleted while its call runs shouldn't lose the row, and a row is
-- never joined for anything but reading.
--
-- Retention: rows older than 180 days are deleted at the API's startup
-- (`ai_usage.KEPT_DAYS`).
--
-- As before: row-level security on, no policies, nothing granted to `anon` or `authenticated`.

create table public.ai_calls (
  id bigint generated always as identity primary key,
  -- When the answer ended.
  at timestamptz not null default now(),
  -- Which call: e.g. 'processing.method', 'weights.search', 'revision.expert', 'chat'.
  kind text not null,
  model text not null,
  effort text,
  max_tokens integer not null,
  -- As OpenRouter reported them: output includes thinking; input excludes the cached prefix,
  -- which is read or written as its own counts.
  input_tokens integer,
  output_tokens integer,
  cache_read_tokens integer,
  cache_write_tokens integer,
  -- 'end_turn'; 'max_tokens' for an answer cut off at the limit; 'error' for a stream that failed
  -- after it started (its output count is then partial).
  stop_reason text,
  -- OpenRouter's usage.cost (USD), when it sent one.
  cost numeric,
  recipe_id bigint,
  version_id bigint,
  demo boolean not null default false
);

create index ai_calls_kind_at_idx on public.ai_calls (kind, at);
-- The startup retention sweep.
create index ai_calls_at_idx on public.ai_calls (at);

alter table public.ai_calls enable row level security;

revoke all on table public.ai_calls from anon, authenticated;
