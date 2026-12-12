-- The rename to recipe_versions (20261211223320) left a `recipe_milestones` view so the release
-- before it kept working while the deploy restarted. That release is gone: the live one, and every
-- later one, reads and writes `recipe_versions` only, so the view goes.

drop view if exists public.recipe_milestones;
