-- Processing no longer returns a reason for a proposed Base pan: one more schema field made the
-- AI Gateway's compiled grammar too large. A proposed Base pan is marked by the words Processing
-- added to a Step for it (`base_pan_added_words`), which Review lists as a Check item.
-- Dropping the column also drops the check that named it; the check is recreated without it.
alter table public.recipe_equipment drop column base_pan_proposed_reason;

alter table public.recipe_equipment
  add constraint recipe_equipment_added_words_only_on_base_pan
  check (is_base_pan or base_pan_added_words = '');
