# Review edits are plain Python on one recipe model, written back as a diff

Decided 2026-12-08, for the editor in Demo mode.

Review edits used to be SQL run straight against the Working copy's tables, so the editor only worked on a Recipe stored in the database. The demo had to offer the same editor without saving anything, and we didn't want a second recipe model or a second copy of the rules. So every edit is now plain Python (`edits.apply_edit`) on one typed model (`recipe_model.Recipe`, the shape `load_parsed` returns). The Author's path reads the Working copy, applies the edit, then writes back only what changed (`working_copy.write_changes`), keeping row ids. The demo applies the same edit to a run held in memory.

## Considered options

- **Keep SQL edits and give the demo a scratch schema or a rolled-back transaction.** Rejected: demo data would still touch the database, and a rollback per edit couldn't keep a run's edits between requests.
- **Delete and re-insert the whole Working copy on each edit.** Rejected: it changes every id, which breaks References, the page's open forms and a weight lookup that is still running.

## Consequences

- The server checks every rule itself in `edits.py`, with a message the Author can act on. The database constraints stay as a backstop. When one fires, `admin.py` logs it as an error: a rule is missing from `edits.py`.
- A slug is a Recipe's, not part of the recipe model. Whether another Recipe already uses it stays a database check in `review.py`, and the demo refuses slug edits.
- A suggestion whose step has changed is cleared in the database rather than kept, so it doesn't come back if the step is changed back.
