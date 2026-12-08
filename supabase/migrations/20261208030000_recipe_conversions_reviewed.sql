-- Review asks the Author once to review all the looked-up ingredient conversions (each is marked
-- in the ingredients list), instead of one Check item per looked-up value. Accept sets this;
-- a new Processing result or a new looked-up value clears it, so the Check item comes back.
--
-- Existing rows start false: a draft with looked-up values shows the one Check item. Published
-- Recipes are unaffected (Check items never block Publish).

alter table public.recipe_contents
  add column conversions_reviewed boolean not null default false;

comment on column public.recipe_contents.conversions_reviewed is
  'Whether the Author accepted the looked-up ingredient conversions as a whole (Review''s Check item).';
