-- Saucepans and pots can be a Recipe's Base pan: a Recipe cooked on the stove (a halwa, a curd,
-- a caramel) names the saucepan or pot it cooks in. A pot is the same at every scale and needs
-- no size. The new value is used by the next migration: Postgres can't use an enum value in the
-- transaction that adds it.
alter type public.equipment_type add value if not exists 'pot' before 'other';
