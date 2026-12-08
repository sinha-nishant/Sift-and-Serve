-- A 9x7 pan joins the rectangular pan's Standard sizes, smallest first. It is the same pan in
-- glass, ceramic or metal: Processing matches a pan by its shape and size, never its material
-- ("9 by 7 glass pan" and "9x7 glass baking dish" are the rectangular pan, size 9x7).
update public.equipment
set standard_sizes = array['9x7'] || standard_sizes
where lower(name) = 'rectangular pan'
  and not ('9x7' = any (standard_sizes));
