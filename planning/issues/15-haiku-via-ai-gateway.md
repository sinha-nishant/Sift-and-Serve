# How do we call Haiku through Vercel AI Gateway?

Type: research
Status: resolved
Blocked by: 

## Question

The Author switched the LLM provider from OpenRouter to Vercel AI Gateway. Facts needed: Haiku model id(s) and per-token pricing on AI Gateway (any markup), the free monthly allowance on a Hobby team and what happens when it runs out, how billing/credits and spend limits work, structured output / strict JSON schema support for Haiku, how to call it from a Python FastAPI backend (OpenAI-compatible endpoint? Anthropic-compatible endpoint? auth via API key vs Vercel OIDC token), provider routing/fallback options, rate limits, web search options (for the liquid-density lookup) and whether they combine with structured output, prompt caching and reasoning-effort controls. Estimate cost per publish (1 parse + 2 Revision calls). Use the Vercel MCP read-only and Vercel docs.

## Answer

- **Model and price:** `anthropic/claude-haiku-5.5` costs $0.10/$0.50 per million input/output tokens (prompts ≤100k), Anthropic's list price. AI Gateway adds **no markup or platform fee**; you pay any card processing fee (rate not published). All 4 providers charge the same: Anthropic, Bedrock, Claude Platform on AWS and Vertex.
- **Free allowance:** every team gets a monthly free credit (no dollar figure published), but it only covers a free-tier subset of models, and **no Claude model is in it**. Haiku on free credit returns a `403`, so the Author must **buy AI Gateway Credits** first.
  - Buying moves the team to the paid tier for good: the free credit stops and the free-tier rate limits are lifted.
  - Credits expire 1 year after purchase. Auto top-up is optional.
  - A zero balance gives `402` on each request. It doesn't pause the Vercel account.
  - Budgets (team, project, key or user; daily, weekly, monthly or never-resetting) return `402 quota_for_entity_exceeded` when hit.
- **Python:** the `anthropic` SDK with `base_url="https://ai-gateway.vercel.sh"` (recommended), or `openai` with `.../v1`.
  - Auth: an `AI_GATEWAY_API_KEY` works anywhere. On Vercel, the OIDC token works instead; read it from the `x-vercel-oidc-token` request header on every request, because it rotates in under an hour.
  - Suggested v1: an API key with its own monthly budget.
- **Strict structured output:** use Anthropic's native `output_config.format` on the Messages API. All 4 Haiku providers list `structured_outputs`, so no `require_parameters` trick is needed.
  - Watch Anthropic's schema limits (24 optional params, 16 union params).
  - Still validate with Pydantic, since `max_tokens` and refusals can break the output.
  - Set `output_config.effort` explicitly and don't send `temperature`.
- **Web search:**
  - Gateway server tools (`vercel:parallel_search` and others) work with any provider on Chat Completions. Parallel `fast` mode is free through 2027-01-31, then $0.005 per search.
  - Anthropic's native `web_search` costs $0.01 per search and isn't available on Bedrock.
  - Neither is documented as combining with strict JSON. Keep search out of the parse call; the ticket 13 A+C plan stands.
- **Cost per publish** (1 parse + 2 Revisions): **about $0.005**, under 2¢ in the pessimistic case.

[findings](../research/haiku-via-ai-gateway.md)
