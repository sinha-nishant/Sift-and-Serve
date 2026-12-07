-- Weight lookups (#43): a weight or volume the Author didn't write is looked up after Processing
-- and stored with where it came from. `source` is the page's URL (a search result, or King
-- Arthur's weight chart); `source_note` is one line on what that page says, for the Author's
-- Review. Water is arithmetic: a note and no URL. Both are null when the Author wrote the value,
-- so a looked-up measure is one with a note.
alter table public.ingredient_measures add column source_note text;

alter table public.ingredient_measures
  add constraint ingredient_measures_source_has_note
  check (source is null or source_note is not null),
  add constraint ingredient_measures_source_note_not_blank
  check (btrim(source_note) <> '');

comment on column public.ingredient_measures.source is
  'URL a looked-up weight or volume came from (weight lookups); null when the Author wrote it or it is arithmetic.';
comment on column public.ingredient_measures.source_note is
  'One line on where a looked-up value came from; null when the Author wrote the value.';
