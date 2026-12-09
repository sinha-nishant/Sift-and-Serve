-- Processing's review judges each ingredient word left plain in a Step or note: one that names a
-- mixture or something else ("the oil" once it is a batter) is cleared, so Review doesn't flag it.
-- Each entry is {text, word}: the text as it was judged, so an edit to that text brings the flag back.
--
-- Existing rows start empty: their flags show as before.

alter table public.recipe_contents
  add column cleared_mentions jsonb not null default '[]'::jsonb;

comment on column public.recipe_contents.cleared_mentions is
  'Ingredient words Processing judged not to name an ingredient line, as [{text, word}] (Review''s flags skip them).';
