-- The Category list, broadened for a site with many Indian recipes. Processing picks from the
-- list it is given (and proposes a new one only when none fits), so these are seeded for it to
-- choose from. Readers see a Category only once it has a published Recipe, so an empty one shows
-- nowhere but the Admin area. Names already on the list (any case) are kept as they are.
insert into public.categories (name) values
  ('Cookies'),
  ('Cakes'),
  ('Breads'),
  ('Pies and pastries'),
  ('Bars and brownies'),
  ('Desserts'),
  ('Candy'),
  ('Indian sweets'),
  ('Savory snacks'),
  ('Frostings and fillings')
on conflict do nothing;

-- Coconut barfi was put in Candy. Barfi and the other mithai in Candy move to Indian sweets: the
-- Recipe, its live content and its Working copy (by id, or as a proposed Category not yet on the
-- list). Milestones keep the Category they were published with.
with sweets as (
  select id from public.categories where lower(name) = 'indian sweets'
), candy as (
  select id from public.categories where lower(name) = 'candy'
), mithai as (
  select r.id
  from public.recipes r
  where r.title ~* '\m(barfi|burfi|ladoo|laddoo|laddu|peda|pedha|halwa|kalakand|mysore pak|chikki|gulab jamun|rasgulla|jalebi|sandesh)\M'
     or exists (
       select 1 from public.recipe_contents c
       where c.recipe_id = r.id
         and c.title ~* '\m(barfi|burfi|ladoo|laddoo|laddu|peda|pedha|halwa|kalakand|mysore pak|chikki|gulab jamun|rasgulla|jalebi|sandesh)\M'
     )
), moved_contents as (
  update public.recipe_contents c
  set category_id = (select id from sweets), proposed_category = null
  where c.recipe_id in (select id from mithai)
    and (c.category_id in (select id from candy) or lower(btrim(c.proposed_category)) = 'candy')
  returning c.recipe_id
)
update public.recipes r
set category_id = (select id from sweets)
where r.id in (select id from mithai)
  and r.category_id in (select id from candy);
