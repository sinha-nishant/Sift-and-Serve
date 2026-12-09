# Several Authors, let in only by Invitation or an approved Waitlist request

Decided 2026-12-09, planning sign-up (not built yet).

v1 had one Author, the site owner, and sign-ups were off. We now let other people publish on the site as Authors, all equal, each owning their own Recipes. The site owner becomes the Admin: an Author who can also edit, Publish, Unpublish or Archive anyone's Recipe. Nobody signs up on their own. An account comes only from the Admin's Invitation or from a visitor's Waitlist request that the Admin approves. An Author's Publish goes live without approval; the Admin is emailed on every Publish and republish and moderates afterwards. The site expects about 10 daily users, so the design favours the simplest controls that bound cost and abuse.

## Considered options

- **Open sign-up.** Rejected: every Author's Processing run costs AI credit the Admin pays for, and an open form invites spam and abuse under the site owner's domain.
- **Private workspaces only (visitors keep their own recipes, nothing goes public).** Rejected: the goal is a small shared cookbook, which the demo's "Sign-up is coming" already promised.
- **Admin approves every Publish.** Rejected: people are already vetted at the door, and Processing's Issues panel already blocks a Publish with Must fix problems. Unpublishing afterwards is enough at this scale.
- **Admin can only Unpublish or Archive, never edit, others' Recipes.** Rejected: the Admin needs to fix a problem directly. Instead every Milestone records who Published it, the Author sees which changes are the Admin's, and can restore an earlier Milestone.

## Consequences

- An Unpublish by the Admin locks the Recipe: its Author can't republish it until the Admin releases it. The Author sees the lock in their Kitchen; there's no email.
- Each Author has a monthly Processing allowance (20 runs at first); the Admin has none.
- Authors sign in with email and password only. TOTP stays required for the Admin, the one account that can change everyone's Recipes.
- Removing an Author Unpublishes and Archives their Recipes, so they can be brought back.
- Readers see a Byline on each Recipe and card; there are no Author pages.
- The signed-in area is shared and renamed the Kitchen; the Admin's Kitchen adds Waitlist requests, Invitations, the Authors and every Recipe.
- The v1 spec and the API's single-Author check need to change before any of this ships.
