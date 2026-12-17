# Demo, Tour and level links: decisions (2026-12-09)

From a design review of the `demo-tutorial` branch (commit 260edd5), which adds the Demo's
before-and-after picture and finished-recipe link, the Expertise Level in recipe addresses, and
the Reader's first-visit Tour. Two lists: what the user decided, and what is still open (each with
the recommended answer, not yet confirmed).

## Decided

1. **Showcase Recipe = the Admin's oldest Recipe still published** (by first Publish; a
   republished Recipe keeps its place). Not any Author's. *Done: the cards API returns `showcase`; the Demo and Tour use it.*
2. **Every recipe address carries its Expertise Level**, Hobbyist included: a plain link becomes
   `?level=hobbyist`. *Done: the page writes it on arrival (replace, no reload).*
5. **The Tour is offered once per browser** (localStorage). Readers never sign in, so per person
   isn't possible; a second device or cleared site data offers it again. *As built.*
6. **The before-and-after picture stays drawn** in the site's styles (follows dark mode, updates
   with the code), not a screenshot. *As built.*

## Also decided (the user agreed with each recommendation)

3. Batch size and grams in the address too? **No: the Level only.**
4. Where is the Tour offered? (a) any Reader page, (b) home and Demo only, (c) a recipe page only
   after a while. **(b): a first visit that lands on a recipe mid-bake doesn't use up the offer.**
   Code today: (a).
7. Glossary (`CONTEXT.md`): **add Demo** (anyone pastes a recipe to see it processed and rewritten;
   nothing saved; avoid "test drive"), **Tour** (the one-time guided walk for Readers; avoid
   "tutorial", "onboarding") and **Showcase Recipe** (the Admin's oldest Recipe still published,
   which the Demo links and the Tour walks through).
8. No published Admin Recipe? **No Showcase Recipe: the Demo hides its "See a finished
   Recipe" button and the Tour ends after the Demo.** (Alternative: fall back to any Author's oldest.)
9. How a plain link gets `?level=hobbyist`: **the browser rewrites the address after load (no
   reload, no history entry); no server redirect.** The canonical address in the page's head stays
   plain for search engines and link previews.
10. The Demo's finished-recipe link **stays at Beginner**; the Tour **starts at Hobbyist** so
   Beginner shows as the change.

## Related branches

- `recipe-page-styling` (worktree `../Recipes-styling`): shared font-size, corner, panel and field
  tokens, and the nine recipe-page changes. Conflicts with `demo-tutorial` in `RecipePage.tsx`,
  `DemoPage.tsx` and `SiteChrome.tsx`; merge styling first, then move this branch's sizes onto
  the tokens.
- Neither branch is pushed. Neither has been checked in a browser (a dev server against the live
  API was refused).
