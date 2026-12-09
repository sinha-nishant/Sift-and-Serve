-- Processing now estimates what a pasted recipe leaves out (the yield, the total and active
-- times, the Base pan's size) with one more model call. An estimated value is stored in its
-- usual column, and named here until the Author accepts it or changes it: each one is a Check
-- item in Review. Keys: "yield", "total_time", "active_time", "pan_size"; each value is the
-- estimate's basis ("prep 20 min + bake 35 min + cool 1 hr").
--
-- Existing rows start with none: their values are the Author's.

alter table public.recipe_contents
  add column estimates jsonb not null default '{}'::jsonb
    check (jsonb_typeof(estimates) = 'object');

comment on column public.recipe_contents.estimates is
  'Values Processing estimated that the Author has not yet accepted or changed: field name to the estimate''s basis (Review''s Check items).';
