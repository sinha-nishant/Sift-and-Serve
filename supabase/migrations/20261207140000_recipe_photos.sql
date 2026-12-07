-- Photos (#52, spec §9): a Recipe's photo is two WebP files in a public Supabase Storage bucket,
-- about 1600 px on the long edge for the recipe page and about 600 px for cards.
--
-- The photo belongs to a content row, like everything else a Reader sees: the Author adds it to
-- the Working copy, and a Publish makes it live with the rest. A Milestone keeps both names, and
-- a replaced photo's files are never deleted, so a restore can bring it back.
--
-- Both names are set, or neither (no photo).

alter table public.recipe_contents
  add column photo_large text check (photo_large ~ '^[A-Za-z0-9_-]+\.webp$'),
  add column photo_small text check (photo_small ~ '^[A-Za-z0-9_-]+\.webp$'),
  add constraint recipe_contents_photo_both_or_neither
    check ((photo_large is null) = (photo_small is null));

-- The bucket. Public means anyone can download an object by its URL (the browser loads photos
-- straight from Supabase's CDN). Nothing else is opened up: storage.objects keeps row-level
-- security with no policies, so `anon` and `authenticated` can't list, upload, replace or
-- delete. Only FastAPI writes, with the project's secret key.
--
-- FastAPI saves only WebP, and each file is well under 5 MB (an upload is at most 20 MB before
-- it is resized).
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('photos', 'photos', true, 5242880, array['image/webp'])
on conflict (id) do nothing;
