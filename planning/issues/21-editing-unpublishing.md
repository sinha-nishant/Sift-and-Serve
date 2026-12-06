# What happens when the Author edits, unpublishes or deletes a published Recipe?

Type: grilling
Status: resolved
Blocked by: 

## Question

Decide:

- Does editing reuse the Publishing wizard, starting from the stored Recipe instead of a paste?
- Which edits regenerate which Revisions. For example, a typo fix in the Hobbyist text vs a changed amount, and whether the Author chooses or the app decides.
- Whether Readers see the old version until the edit is published again (a draft alongside the live Recipe).
- Unpublish (hide, keep everything) vs delete (remove rows and the photo), and whether delete needs a confirm step or a grace period.
- What happens to the URL (slug) when the title changes.

## Comments

**2026-12-06, round 1 (Author).**
1. Editing opens the Publishing wizard at "Check the reading", filled from the stored Recipe. The Paste step stays available to start over from new text, which runs the parse again.
2. Rewrites are needed only when the Hobbyist step wording changes. Amount, pan, time and temperature edits reach every level through references. The Author chose option **(b)**: stale Beginner and Expert versions are rewritten automatically when the Author presses "Publish changes".
3. Edits go to a draft copy. Readers see the live version until "Publish changes", and the draft can be discarded.
4. Unpublish hides the Recipe, keeps everything, and can be undone in one click. Delete removes the Recipe, its versions and its photo for good, after the Author types the title to confirm. There's no trash.
5. URLs are `/recipes/<slug>`. The slug comes from the title at first publish and never changes on rename. The Author can edit it before first publish only.
6. Scales are recomputed after an edit. Per-scale overrides are kept, and flagged on the Scales step when the base value they override changed.
7. **Version history: keep it** (changed from the recommendation). The Author asked whether Supabase supports milestoning natively. Findings:
   - Postgres has no built-in system-versioned (temporal) tables. Neither temporal-tables extension (`temporal_tables`, `periods`) is in the `recipes` project's extension list (checked 2026-12-06 with the Supabase MCP).
   - `pgaudit` writes statements to the Postgres logs. It isn't a queryable history of rows.
   - Point-in-time recovery is a paid add-on. It restores the whole database, not one Recipe.
   - So history is built in the app. Proposal sent to the Author: a snapshot of the whole Recipe per publish.

**2026-12-06, round 2 (Author).** 7a and 7b agreed; 7c: keep old photos. 7d: **deleting a Recipe is not an option, only unpublishing.** This replaces round 1's answer 4. The saved copies are named **Milestones** (the Author's word), because the glossary reserves Revision and avoids "version".

## Answer

- **Editing:** the Edit button opens the Publishing wizard at "Check the reading", filled from the stored Recipe.
  - Changes go to a **Draft**. Readers keep seeing the live Recipe until "Publish changes", and a Draft can be discarded.
  - "Paste" stays available to start over from new text, which runs the parse again.
- **Rewrites:**
  - Amount, pan, time and temperature edits reach every level through references, so they need no rewrite.
  - A change to the Hobbyist step wording makes Beginner and Expert stale. Stale Revisions are rewritten automatically, with their checks, when the Author presses "Publish changes".
- **Scales:** recomputed after every edit. Per-scale overrides are kept, and flagged on the Scales step when the base value they override changed.
- **URLs:** `/recipes/<slug>`.
  - The slug comes from the title at first publish and can be edited before then.
  - It never changes afterwards, renames included, so links keep working.
- **Unpublish, never delete:**
  - Unpublishing clears `published_at`. The Recipe, its Milestones and its photos stay, and one click publishes it again.
  - There is no delete in the app. Removal, if ever needed, is a manual database job.
- **Milestones (version history):**
  - Every publish saves a Milestone: a full copy of the Recipe as published, in a `recipe_milestones` table with a number and date. It holds all three levels, scales, overrides, Equipment and the photo reference.
  - The Admin area lists a Recipe's Milestones, and each one can be viewed.
  - "Restore" copies a Milestone into the Draft, which the Author then publishes as usual. A restore creates a new Milestone, so nothing is overwritten.
  - Replaced photos are kept, so old Milestones restore with their photo. This counts against the 1 GB Storage allowance; see the photo handling ticket.
  - Supabase has no native milestoning: Postgres has no system-versioned tables, the temporal-table extensions aren't available on the project, `pgaudit` only writes logs, and point-in-time recovery is paid and restores the whole database. So Milestones are built in the app.
