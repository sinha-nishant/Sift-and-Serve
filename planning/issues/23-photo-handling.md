# How are recipe photos sized, stored and served?

Type: grilling
Status: resolved
Blocked by: 22

## Question

Supabase Storage, a public bucket, and uploads through FastAPI are decided. Decide:

- The maximum upload size and accepted formats (HEIC from iPhones?).
- Resizing before saving: in the browser or in FastAPI (Pillow), the target widths (the recipe page and the browsing thumbnail), and the format (WebP or JPEG) and quality.
- Whether to keep the original.
- Cache headers, and how a replaced photo gets a new file name.
- What happens near the free plan's limits: 1 GB storage and 5 GB + 5 GB monthly downloads. Replaced photos are kept for Milestones (editing ticket), and the home page grid loads one thumbnail per card (browsing ticket, layout A).

## Answer

Decided with the Author on 2026-12-06 (P1–P6 agreed as recommended).

- **Upload:** browser → FastAPI → a public Supabase Storage bucket.
  - Accepted formats: JPEG, PNG, WebP and HEIC (iPhone), up to 20 MB.
  - FastAPI decodes the photo with Pillow plus a HEIC plugin. The work runs off the request loop, so other requests aren't blocked.
- **Saved files:** two WebP files per photo; the original upload isn't kept.
  - About 1600 px on the long edge, for the recipe page.
  - About 600 px, for the home page card.
  - Estimated about 300 KB + 60 KB per photo.
- **Names and caching:** each upload gets a new random file name, served with `Cache-Control: public, max-age=31536000, immutable`. A replaced photo is always a new name. Old files stay for Milestones.
- **Cropping:** none on save. Cards crop on screen to a fixed shape, and the recipe page shows the full photo.
- **Limits:**
  - The Admin area shows Storage used and warns at 80% of the free plan's 1 GB, which is roughly 2,800 photos at the estimate.
  - Downloads (5 GB + 5 GB cached a month) aren't tracked in v1.
