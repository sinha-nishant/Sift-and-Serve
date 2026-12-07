-- The Equipment list gains the two stovetop Base pans (see the previous migration).
insert into public.equipment (name, type, standard_sizes) values
  ('saucepan', 'pot', '{}'),
  ('pot', 'pot', '{}')
on conflict do nothing;
