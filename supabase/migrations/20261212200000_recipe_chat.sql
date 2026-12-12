-- Recipe chat (docs/spec-reader-chat.md §4): a Reader's chat about a published Recipe, which
-- may edit a private copy of it.
--
-- - `chat_calls`: one row per AI call started, signed in or anonymous. The limits counter; it
--   holds no message content. Anonymous rows are deleted after 30 days, at startup.
-- - `recipe_chats`: one row per signed-in chat, with the edited copy.
-- - `chat_turns`: one row per completed turn of a signed-in chat.
-- - `chat_settings`: the kill switch, one row, off until the Admin turns it on.
-- - `ai_credit_alerts`: one row, when the last out-of-credits email went to the Admin.
--
-- `account_id`s are Supabase Auth users' ids, with no foreign key to `auth.users` (the authors
-- migration's rule: the app's tables never depend on Supabase's own schema).
--
-- As before: row-level security on, no policies, nothing granted to `anon` or `authenticated`.

create table public.chat_calls (
  id bigint generated always as identity primary key,
  -- `recipe_chats.id` for a signed-in chat; the minted key for an anonymous one.
  chat_key text not null,
  account_id uuid,
  -- HMAC-SHA256 of the caller's IP (IPv4, or the IPv6 /64); anonymous calls only.
  client_key text,
  kind text not null check (kind in ('message', 'tap', 'rewrite')),
  -- The call a retry repeats.
  parent bigint references public.chat_calls (id) on delete cascade,
  started_at timestamptz not null default now(),
  ended_at timestamptz,
  outcome text not null default 'running'
    check (outcome in ('running', 'done', 'failed', 'aborted', 'interrupted')),
  counted boolean not null default true,
  cost numeric,
  output_tokens integer,
  constraint chat_calls_signed_in_or_anonymous check (account_id is null or client_key is null)
);

create index chat_calls_account_started_idx on public.chat_calls (account_id, started_at);
create index chat_calls_client_started_idx on public.chat_calls (client_key, started_at);
create index chat_calls_chat_key_idx on public.chat_calls (chat_key);
-- The startup sweep, the stuck check and the restart check.
create index chat_calls_running_idx on public.chat_calls (started_at) where outcome = 'running';

alter table public.chat_calls enable row level security;

revoke all on table public.chat_calls from anon, authenticated;

create table public.recipe_chats (
  id bigint generated always as identity primary key,
  account_id uuid,
  recipe_id bigint not null references public.recipes (id) on delete restrict,
  -- The Version live when the chat started.
  version_id bigint not null references public.recipe_versions (id) on delete restrict,
  started_level text not null check (started_level in ('hobbyist', 'beginner', 'expert')),
  started_at timestamptz not null default now(),
  -- Set by Start over; the old chat is kept.
  cleared_at timestamptz,
  copy jsonb not null check (jsonb_typeof(copy) = 'object'),
  level_states jsonb not null check (jsonb_typeof(level_states) = 'object'),
  -- Bumped on each copy write; a write checks it as a guard.
  revision integer not null default 0
);

-- One open chat per person per Recipe.
create unique index recipe_chats_one_open on public.recipe_chats (account_id, recipe_id)
  where cleared_at is null;

alter table public.recipe_chats enable row level security;

revoke all on table public.recipe_chats from anon, authenticated;

create table public.chat_turns (
  chat_id bigint not null references public.recipe_chats (id) on delete cascade,
  n integer not null check (n >= 1),
  kind text not null check (kind in ('message', 'tap', 'rewrite')),
  level text not null check (level in ('hobbyist', 'beginner', 'expert')),
  scale numeric not null,
  -- The typed text, or the tapped Option's label.
  reader_text text,
  option text,
  -- The ids the model listed (logged only).
  could_mean jsonb,
  -- Before and after the id filter.
  reply_raw text,
  reply_clean text,
  options jsonb,
  -- The op lists of the first answer and the retry.
  edits jsonb,
  retry_edits jsonb,
  findings jsonb,
  applied boolean not null default false,
  -- The history note for a turn whose edits failed.
  note text,
  call_id bigint references public.chat_calls (id) on delete set null,
  created_at timestamptz not null default now(),
  primary key (chat_id, n)
);

alter table public.chat_turns enable row level security;

revoke all on table public.chat_turns from anon, authenticated;

-- The kill switch: one row, read on every chat request, set from the Kitchen by the Admin.
create table public.chat_settings (
  id boolean primary key default true check (id),
  enabled boolean not null default false,
  updated_at timestamptz not null default now()
);

insert into public.chat_settings (id, enabled) values (true, false);

alter table public.chat_settings enable row level security;

revoke all on table public.chat_settings from anon, authenticated;

-- When the last out-of-credits email went to the Admin: at most one a day from any process.
create table public.ai_credit_alerts (
  id boolean primary key default true check (id),
  last_sent_at timestamptz
);

insert into public.ai_credit_alerts (id) values (true);

alter table public.ai_credit_alerts enable row level security;

revoke all on table public.ai_credit_alerts from anon, authenticated;
