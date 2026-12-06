# How does the Author sign in?

Type: grilling
Status: resolved
Blocked by: 03

## Question

Pick the Author authentication method and admin surface: Supabase Auth method, how sign-up is locked to the single Author, where the admin UI lives (route under /recipes?), session handling between React and FastAPI. Supabase Auth site/redirect URLs must be `https://www.sinhanishant.com/recipes/...` and work through the `baking-streak` rewrite proxy.

## Answer

Builds on *What do Supabase's free-tier limits and auth options mean for us?*

- **Method:** Supabase Auth, email + password, **plus TOTP second factor** (authenticator app). Sign-ups disabled; the Author's user created by hand.
- **Admin area:** `www.sinhanishant.com/recipes/admin` (sign-in at `/recipes/admin/login`). Not linked from Reader pages, `noindex`.
- **Signed-in Author on Reader pages:** an **Edit** button on each recipe page jumps to that recipe in the Admin area. Readers never see it.
- **Session:** stay signed in until explicit sign-out (Supabase refresh tokens); MFA required on each new sign-in.
- **Password reset:** Supabase built-in email (works for team-member addresses, 2/h, best-effort); Supabase dashboard as fallback. No custom SMTP.
- **Mechanics (decided, not user-facing):** React holds the Supabase session via supabase-js and sends the access token as `Authorization: Bearer` to FastAPI. FastAPI verifies it locally against the project JWKS (ES256, `iss`, `aud = authenticated`, `exp`), requires `aal2` (MFA satisfied), and requires `sub == AUTHOR_USER_ID`. Supabase Site URL = `https://www.sinhanishant.com/recipes`; redirect URLs under that path.
