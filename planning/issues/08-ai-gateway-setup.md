# Set up Vercel AI Gateway billing and access

Type: task
Status: resolved
Blocked by: 

## Question

HITL for the Author (exact steps depend on the AI Gateway research ticket): enable AI Gateway on the Vercel team, buy AI Gateway Credits (required: the free monthly credit doesn't cover Claude models, and buying moves the team to the paid AI Gateway tier for good; credits expire after a year, so buy small), create an API key with its own budget for the app (recommended over OIDC). Record where credentials live (not the values) and the spend limit. Unblocks hands-on parse/Revision prompt testing.

(Retargeted from the earlier OpenRouter setup after the Author switched to Vercel AI Gateway.)

## Answer

Done by the Author on 2026-12-05.

- **Credits:** first tried the $5 free monthly credit, which returned `403 RestrictedModelsError` for Haiku (confirming the research: free credit excludes Claude). The Author then purchased **$10** of AI Gateway Credits, so the team is now on the paid AI Gateway tier. `/v1/credits` reported a balance of $15 afterwards.
- **Budget:** a **$10/month team-wide** budget (not per key).
- **Key:** an AI Gateway API key stored locally in `/Users/nishantsinha/Projects/Recipes/.env` as `AI_GATEWAY_API_KEY` (value never printed or recorded). `.env` must be gitignored when the repo is created; it becomes a Vercel env var once the recipes project exists.
- **Smoke test (passed):** one Messages-API call to `https://ai-gateway.vercel.sh/v1/messages` with `model: anthropic/claude-haiku-5.5`, `output_config.effort: low`, and a strict `output_config.format` JSON schema, parsing "Granulated sugar (Domino): 150g (~3/4 cup)". It returned HTTP 200 in ~1.9 s with valid schema output `{"item":"Granulated sugar","brand":"Domino","weight_g":150,"volume":{"quantity":0.75,"unit":"cup"}}`. Usage was 468 input + 58 output tokens and 0 thinking tokens at low effort (≈ $0.00008).
- **Local dev gotcha:** the python.org Python 3.13 on this Mac fails TLS verification (`CERTIFICATE_VERIFY_FAILED`). Fix this when setting up dev (run its "Install Certificates.command" or use `certifi`); the test used system `curl` instead.
