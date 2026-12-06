# How do we serve the site at sinhanishant.com/recipes?

Type: research
Status: resolved
Blocked by: 

## Question

How is www.sinhanishant.com hosted today (which Vercel project/team, framework, domain config), and what are the options to serve this app under the `/recipes` path — e.g. Vercel rewrites from the existing project to a separate project, multi-zones, or a base path within the existing project? What does each mean for the React build (base path, asset URLs, client routing)? Use the Vercel MCP read-only.

## Answer

**Today:** www.sinhanishant.com is the Vercel project `baking-streak` in the team "Nish's projects" (`nishs-projects-9239c964`). It is a Vite/React SPA with no router and no `vercel.json`. It is deployed by CLI from `~/Projects/BakingStreak/baking_streak` and is not in git. `www` is a CNAME to Vercel. The apex is still on Squarespace, which 301s to `www`. `/recipes` currently returns 404, so the path is free.

**Options:**
- **(A)** Separate `recipes` project, plus an external rewrite in `baking-streak`: `/recipes/:path*` → `https://<recipes>.vercel.app/:path*`. Free, with no feature cap. It adds a proxy hop. Turn on rewrite caching, because the project predates April 2026.
- **(B)** Vercel Microfrontends. Hobby gets 2 projects and 50K routed requests/month, and Vite support is experimental.
- **(C)** One project using Services. Services receive the un-stripped `/recipes` path, and this option couples the personal site to this repo.

**React build (A):** set Vite `base: '/recipes/'`, use `BrowserRouter basename="/recipes"`, call the API relatively at `/recipes/api/...`, and add an SPA fallback rewrite in the recipes project.

**Recommended (the Author decides):** A. Within it, one Recipes project uses Services (Vite frontend plus FastAPI at `/api`), and the rewrite targets that project's public production `.vercel.app` alias. Generated deployment URLs are behind Vercel Authentication.

[findings](../research/hosting-under-sinhanishant.md)
