# Do Reader pages read from Supabase directly or through FastAPI?

Type: grilling
Status: resolved
Blocked by: 01, 03

## Question

Decide the Reader read path: the React app reads published Recipes straight from Supabase (public RLS policies) or every read goes through FastAPI. Trade-offs: Vercel invocation/CPU allowances and cold starts on Reader traffic, RLS complexity and exposure, caching (static generation / CDN), and where Author-only writes go.

## Answer

Decided with the Author, 2026-12-05.

- **Read path:** every Reader read goes through FastAPI. The React app never queries Supabase tables. The Author chose this over direct Supabase reads, and over a single public database function, accepting these trade-offs:
  - Python cold starts (about 1–3 s on an idle function).
  - Vercel function usage on every page view, where overage pauses the whole Vercel account, including www.sinhanishant.com.
  - In return, the table layout stays private, there is one access point, and FastAPI can later write link-preview tags into the page.
- **Writes:** only through FastAPI, after the existing JWT check (MFA and the Author's user id). The database allows no writes from the browser at all.
- **Storage shape:** normalized tables (Recipe, Ingredient groups, Ingredient lines, measures, Steps, References, Equipment).
  - Revisions are stored as Steps per Expertise Level, in the same steps table with a level column.
  - Scaled amounts are stored per scale (½×, 1×, 2×) on each measure.
  - Each scale's pan, yield and Author overrides go in a small per-scale table.
  - Every number a Reader sees is stored, never computed in the browser.
- **Hidden until published:** Recipes carry a `published_at` timestamp. Reader endpoints return only Recipes where it is set. Naming drafts, and whether to save them, is left to the Publishing flow ticket.
- **Database access:** Supabase's public data API is turned off. FastAPI connects to Postgres through Supabase's connection pooler (Supavisor, transaction mode, suited to serverless). Row-level security stays on as a backstop. Supabase Auth and Storage keep working without the data API.
- **Caching:** none in v1, not even edge caching of FastAPI responses (Author's call). That makes rate limiting on the Reader routes more important (see Abuse protection in the map's open items).
- **Photos:** a public Supabase Storage bucket. Readers load images directly, with long cache headers. Only FastAPI uploads, via signed upload URLs. File names are random, so a draft's photo isn't findable.
