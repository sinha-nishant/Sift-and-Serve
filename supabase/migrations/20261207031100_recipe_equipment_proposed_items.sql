-- Review (#44): the Author can add an item that isn't on the Equipment list yet ("New item for
-- the list..."). Like a proposed Category, it stays on the Working copy and joins the list only
-- when the Recipe is published, so a Recipe's Equipment row names either a list item or a
-- proposed new one (its name and type).
alter table public.recipe_equipment alter column equipment_id drop not null;

alter table public.recipe_equipment
  add column proposed_name text check (btrim(proposed_name) <> ''),
  add column proposed_type public.equipment_type;

alter table public.recipe_equipment
  add constraint recipe_equipment_list_item_or_proposed check (
    (equipment_id is not null and proposed_name is null and proposed_type is null)
    or (equipment_id is null and proposed_name is not null and proposed_type is not null)
  );
