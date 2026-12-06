# Research: calling Claude Haiku through Vercel AI Gateway

Ticket: [15 — How do we call Haiku through Vercel AI Gateway?](../issues/15-haiku-via-ai-gateway.md)
Researched: 2026-12-05. Sources are first-party: the Vercel AI Gateway docs, the live public model catalog (`GET https://ai-gateway.vercel.sh/v1/models` and the Vercel MCP `list_ai_gateway_models` / `get_ai_gateway_model`, both read-only), the public models page's embedded data, and Anthropic's platform docs. No key, budget or credit was created and no model call was made, so nothing here has been tested end to end.

This replaces the OpenRouter-specific parts of [openrouter-haiku.md](openrouter-haiku.md) and [liquid-density-lookup.md](liquid-density-lookup.md). The model facts in those files (Haiku 5.5 release, tokenizer, no `temperature`) still hold.

## TL;DR

- **Model id:** `anthropic/claude-haiku-5.5` (Claude Haiku 5.5). There is also `anthropic/claude-haiku-5.5-batch` (half price, async only) and the older `anthropic/claude-haiku-4.5`.
- **Price:** $0.10 per million input tokens and $0.50 per million output tokens for prompts up to 100k tokens. That is Anthropic's list price. **AI Gateway adds no markup and no platform fee on tokens.** You pay any card processing fee (the amount isn't published).
- **Free allowance: it doesn't cover Haiku.** Every team gets a monthly free credit, but it only works on a "free tier" subset of models. **No Claude model is in that subset**, Haiku 5.5 included. A Haiku request on free credit gets a `403` that names the free tier. **The Author must buy AI Gateway Credits before the first Haiku call.** Buying credits moves the team to the paid tier for good: the monthly free credit stops and the free-tier rate limits go away. The docs don't give a dollar figure for the free credit.
- **When money runs out:** a zero balance returns `402`, and nothing pauses the Vercel account. Purchased credits expire one year after purchase. Auto top-up is optional and off by default. Budgets (team, project, API key or user; daily, weekly, monthly or never-resetting) return `402 quota_for_entity_exceeded` once they're hit.
- **Python:** the official `anthropic` SDK with `base_url="https://ai-gateway.vercel.sh"`, or the `openai` SDK with `base_url="https://ai-gateway.vercel.sh/v1"`. Both are documented first-class options. **Leaning Anthropic Messages**, because it passes Anthropic's native `output_config.format` (grammar-constrained JSON) and `output_config.effort` straight through.
- **Auth:** an AI Gateway API key (`AI_GATEWAY_API_KEY`) works anywhere. On a Vercel deployment, the per-request OIDC token can be used instead, read from the `x-vercel-oidc-token` request header. It rotates in under an hour, so read it on every request.
- **Structured output:** yes. All 4 Haiku 5.5 providers (Anthropic, Bedrock, Claude Platform on AWS, Vertex) list `response_format` and `structured_outputs`, so the OpenRouter `require_parameters` trick isn't needed.
- **Web search:** two kinds.
  - Anthropic's native `web_search` tool costs $0.01 per search. It works on Anthropic, Vertex and Claude Platform on AWS, **not Bedrock**.
  - AI Gateway's own server tools (`vercel:parallel_search`, `vercel:exa_search`, `vercel:perplexity_search` and others) work with any model and provider. **Parallel in `fast` mode is free through 2027-01-31**, then $0.005 per search.
  - Combining either with strict JSON output is **undocumented**. Anthropic's native search carries the known citations-vs-structured-outputs risk; the gateway tools probably avoid it (see §7).
- **Cost per publish** (1 parse + 2 Revision calls): **about $0.005** in tokens, the same as on OpenRouter but without OpenRouter's 5.5% credit fee. The pessimistic case is ~$0.015.

## 1. Model ids and catalog facts

From `GET /v1/models` and `get_ai_gateway_model("anthropic/claude-haiku-5.5")`, fetched 2026-12-05:

| Id | Context / max out | Input / output $ per MTok (≤100k prompt) | >100k prompt | Cache read / write (5 min) |
|---|---|---|---|---|
| `anthropic/claude-haiku-5.5` | 1M / 128k | $0.10 / $0.50 | $0.50 / $2.50 | $0.01 / $0.125 |
| `anthropic/claude-haiku-5.5-batch` | 1M / 128k | $0.05 / $0.25 | $0.25 / $1.25 | $0.005 / $0.0625 |
| `anthropic/claude-haiku-4.5` | 200k / 64k | $1 / $5 | — | $0.10 / $1.25 |

Other catalog fields for Haiku 5.5:

- **Tags:** `structured-output`, `tool-use`, `reasoning`, `web-search`, `explicit-caching`, `vision`, `file-input`.
- **`temperature: false`:** don't send `temperature`. This matches the earlier OpenRouter finding.
- **`reasoning_options`:** a toggle, plus effort values `none`, `low`, `medium`, `high`, `xhigh` and `max`. Reasoning isn't mandatory, so thinking can be turned off.
- **`supported_parameters`:** `max_tokens`, `stop`, `tools`, `tool_choice`, `reasoning`, `include_reasoning`, `response_format`, `structured_outputs`.
- **Data handling:** `zdr: "all"` and `no_training: "all"`. Every provider endpoint has zero data retention and no-training flags.
- **Regional pricing:** regions `au`, `eu`, `jp` and `us` carry about a 10% regional price ($0.11 / $0.55). That only applies if regional inference is requested, so the base price is what we pay.

**Providers serving Haiku 5.5** (per-endpoint data, same fetch; latency is p50 over the last hour):

| Provider slug | Max out | `structured_outputs` | Native web search price | Uptime (1 day) | p50 latency |
|---|---|---|---|---|---|
| `anthropic` | 128k | yes | $0.01 | 99.98% | 681 ms |
| `bedrock` | **64k** | yes | **none** (no `web-search` tag) | 100% | 495 ms |
| `claudeaws` (Claude Platform on AWS) | 128k | yes | $0.01 | 99.37% | 804 ms |
| `vertexAnthropic` | 128k | yes | $0.01 | 88.85% | 706 ms |

All four charge identical token prices. The model's `released` timestamp (1791331200) is 2026-10-07, which matches Anthropic's Haiku 5.5 release date (see [openrouter-haiku.md](openrouter-haiku.md) §1).

## 2. Pricing, markup and fees

Source: [AI Gateway Pricing](https://vercel.com/docs/ai-gateway/pricing) (updated 2026-11-13) and the [FAQ](https://vercel.com/docs/ai-gateway/faq) (updated 2026-12-02).

- **No markup:** "AI Gateway charges no markup and no platform fee on tokens. You pay the provider's list price on a pay-as-you-go basis."
- **Processing fees:** "You're responsible for any payment processing fees that may apply." The docs don't give a percentage. Only Enterprise invoicing avoids it.
- **Optional add-ons** are off by default. None is needed here:
  - Custom Reporting.
  - Team-wide provider allowlist: Pro only. The per-request `only` filter is free.
  - Team-wide ZDR: Pro, Enterprise or purchased credits. Per-request ZDR is free.
  - Regional endpoints: Pro only, +5%. They return `403` on Hobby.
  - BYOK without fallback.
- **Expiry:** "Purchased credits expire one year after purchase" ([FAQ](https://vercel.com/docs/ai-gateway/faq)).
- **Spend tracking:** `GET /v1/credits` returns the balance and lifetime spend. `GET /v1/generation` returns the cost of one request.

## 3. Free tier, Hobby, and what happens when money runs out

Sources: [Pricing → Free and paid tiers](https://vercel.com/docs/ai-gateway/pricing#free-and-paid-tiers), [Rate Limits](https://vercel.com/docs/ai-gateway/rate-limits) (updated 2026-11-18), [FAQ → Why did my request fail?](https://vercel.com/docs/ai-gateway/faq), and the [free-tier models page](https://vercel.com/ai-gateway/models?freeTier=true).

- **Every team gets a free tier.** "Every Vercel team account gets access to both a free tier and a paid tier." The free tier is "a monthly included credit, not an expiring trial."
- **Free credit amount:** none of the docs, the AI Gateway landing page or the pricing page states a dollar figure. Treat it as unknown.
- **Haiku is not on the free tier.**
  - The pricing page says "The free tier includes a subset of models, not the full catalog. ... To use any other model, purchase AI Gateway Credits."
  - The models page's embedded catalog data has an `availableToFreeTier` flag. It is `false` for `claude-haiku-5-5`, `claude-haiku-4-5` and every other Claude model (Opus, Sonnet, Fable). Free-tier models are mostly open-weight and small models, plus some older OpenAI and Gemini models.
  - Per the FAQ, a request for a non-free-tier model on free credit returns `403` "whose message names the free tier".
  - **So the monthly free credit can't fund a single Haiku call.**
- **Free credit needs a card on file:** "`403` with `customer_verification_required`: The team must add a valid payment method before using free credits."
- **Buying credits ends the free tier:** "Once you purchase credits, your account transitions to the paid tier and the monthly free credit no longer applies." The paid tier unlocks every model and removes the free-tier rate limits.
- **Out of money:** "`402` whose `type` is not `quota_for_entity_exceeded`: The team does not have a positive credit balance. Every request needs one." The fix is to add credits.
  - This is a per-request rejection only. **AI Gateway usage doesn't pause the Vercel account.** That differs from the Hobby platform-overage pause in ticket 02. On Pro, AI Gateway usage also isn't counted in Vercel Spend Management ([Budgets](https://vercel.com/docs/ai-gateway/observability-and-spend/budgets)).
- **Buying and topping up:** credits are bought in the dashboard (AI Gateway → balance button → amount → pay). Auto-reload is "disabled by default" and can top up to a target balance below a threshold. The docs don't state a minimum purchase.
- **The Author's team:** Vercel MCP `list_teams` shows one team, "Nish's projects" (`team_InzzKgihaf55wqY4v8UZcZ7M`). `get_team` didn't return a plan field. Ticket 02 established Hobby. Nothing on the pricing page stops a Hobby team from buying AI Gateway Credits. Only regional endpoints and the team-wide allowlist are Pro-only.

## 4. Budgets and spend limits

Source: [Budgets and Spend Limits](https://vercel.com/docs/ai-gateway/observability-and-spend/budgets) (updated 2026-11-19).

- **Scopes:**
  - Team.
  - Project: counts OIDC tokens from that project's deployments, plus API keys scoped to the project. A key can only be scoped to a project via the REST API `projectId` field.
  - API key.
  - User.
- **Refresh periods:** `daily`, `weekly`, `monthly` or `none` (cumulative). They reset at UTC boundaries.
- **When a budget is hit:** `402` with `type: "quota_for_entity_exceeded"` until the reset or until the limit is raised.
- **Soft cap:** "the request that crosses the limit still completes."
- **Spend alerts:** optional emails at 50%, 75% and 100%.
- **Defaults and enforcement:** budgets are optional, and there is no limit without one. The minimum is $1. A new key budget can take a minute or two to be enforced.
- **Suggested setup** (the Author does this, not this ticket): a monthly API-key or project budget of a few dollars. That also limits the damage if the key leaks or a bot spams the publish route.

## 5. Calling it from Python (FastAPI) and auth

Sources: [Python with AI Gateway](https://vercel.com/docs/ai-gateway/sdks-and-apis/python) (updated 2026-12-02), [Anthropic Messages API](https://vercel.com/docs/ai-gateway/sdks-and-apis/anthropic-messages-api), [OIDC](https://vercel.com/docs/ai-gateway/authentication-and-byok/oidc) (updated 2026-11-08), [FAQ](https://vercel.com/docs/ai-gateway/faq).

**Three documented surfaces, all usable from Python:**

| Surface | SDK | Base URL | Structured output field | Effort field |
|---|---|---|---|---|
| Anthropic Messages (`POST /v1/messages`) | `anthropic` | `https://ai-gateway.vercel.sh` (no `/v1`) | `output_config.format` (GA) | `output_config.effort` + `thinking: {type: "adaptive"}` |
| OpenAI Chat Completions (`POST /v1/chat/completions`) | `openai` | `https://ai-gateway.vercel.sh/v1` | `response_format: {type: "json_schema", ...}` | `extra_body={"reasoning": {"effort": ...}}` or `reasoning_effort` |
| OpenAI Responses | `openai` | `https://ai-gateway.vercel.sh/v1` | — | `reasoning={"effort": ...}` |

- **Other routes:** an AI SDK for Python exists, but it is "public beta". Pydantic AI, LiteLLM and LangChain integrations also exist.
- **Gateway options:** routing, fallbacks and caching go in `extra_body={"providerOptions": {"gateway": {...}}}`. Both SDKs accept this.

**Why lean towards the Anthropic SDK:**

- The Messages surface "implements the same specification as the Anthropic Messages API". `output_config.format` is Anthropic's grammar-constrained structured output, documented by Anthropic as guaranteeing schema compliance, with the exceptions in §6.
- On Chat Completions, Vercel's doc says `strict` turns on "strict schema adherence for OpenAI models". It doesn't say how `json_schema` is enforced for Claude. A Vercel text-generation example does send `strict: True` with `anthropic/claude-sonnet-5`, which suggests it works, but the mapping isn't documented.
- The Anthropic SDK's `client.messages.parse(output_format=PydanticModel)` helper (Anthropic docs) fits FastAPI and Pydantic. **Not verified against the gateway.**

**Auth:**

- **API key:** `AI_GATEWAY_API_KEY` as the SDK's `api_key`. Sent as `Authorization: Bearer` or `x-api-key`. Works from any host, including local dev. Keys can carry their own budget and an expiry.
- **OIDC:** on a Vercel deployment, Vercel passes the project's OIDC token to every function invocation in the `x-vercel-oidc-token` request header.
  - "In Python, read the token from the `x-vercel-oidc-token` request header in a deployed function, or from `VERCEL_OIDC_TOKEN` in local development."
  - Only the AI SDK refreshes the token automatically. With the OpenAI or Anthropic SDK, "get the current token inside your request handler on every request, not once at startup", because Vercel rotates it in under an hour.
  - Locally, `vercel env pull` writes a `VERCEL_OIDC_TOKEN` that lasts 12 hours.
- **Trade-off:**
  - OIDC means no secret to manage, and spend automatically counts toward a **project** budget.
  - An API key is simpler: build one client at startup, and the same code runs locally and on Vercel.
  - A reasonable v1 is an API key with its own monthly budget, stored as a Vercel env var.

**Sketch (not run):**

```python
import anthropic, os
client = anthropic.Anthropic(api_key=os.environ["AI_GATEWAY_API_KEY"], base_url="https://ai-gateway.vercel.sh")
msg = client.messages.create(
    model="anthropic/claude-haiku-5.5",
    max_tokens=16000,
    system=PARSE_PROMPT,
    messages=[{"role": "user", "content": free_text}],
    thinking={"type": "adaptive"},
    output_config={"effort": "low", "format": {"type": "json_schema", "schema": RECIPE_SCHEMA}},
)
# check msg.stop_reason ("max_tokens"/"refusal") before json.loads(text block); validate with Pydantic
```

**Error codes to handle** ([FAQ](https://vercel.com/docs/ai-gateway/faq), [Rate Limits](https://vercel.com/docs/ai-gateway/rate-limits)):

| Status | Meaning |
|---|---|
| `401` | Bad or expired key or token. |
| `402` | No balance, or (with `quota_for_entity_exceeded`) a budget was hit. |
| `403` | Free-tier model restriction, payment-method verification, or an allowlist. |
| `429` | Rate limit. Honor `retry-after`, otherwise back off exponentially. |

## 6. Structured output (strict JSON schema) for Haiku

- **Gateway side:**
  - [Anthropic Messages structured outputs](https://vercel.com/docs/ai-gateway/sdks-and-apis/anthropic-messages-api/structured-outputs) supports `output_config.format` (GA, no beta header) and the deprecated `output_format` (needs the `structured-outputs-2025-11-13` header). `format` and `effort` can share one `output_config`.
  - [Chat Completions structured outputs](https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions/structured-outputs) supports `response_format: {type: "json_schema", json_schema: {name, schema, strict}}`.
- **Every Haiku 5.5 provider supports it:** all 4 provider endpoints list `structured_outputs` (§1). Unlike OpenRouter, routing can't land on an endpoint without it. Anthropic lists Bedrock, Claude Platform on AWS and Google Cloud among the platforms where structured outputs are stable ([Anthropic structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)).
- **Schema rules** ([Anthropic structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)):
  - `additionalProperties: false` on every object.
  - No recursion, no `oneOf`, no numeric or string length constraints. Array `minItems` may only be 0 or 1.
  - Limits: **24 optional parameters** and **16 union-typed (`anyOf` / nullable) parameters** per request, plus an internal grammar-size limit ("Schema is too complex for compilation"). **The Recipe schema (ingredient groups, measures, References) should be checked against these limits early.** Making fields required with explicit nulls counts as union types, and those are capped too.
- **When output can break the schema:**
  - `stop_reason: "refusal"`.
  - `stop_reason: "max_tokens"` (truncated JSON).
  - Enum values may come back with different capitalization.
  - So validate with Pydantic anyway, and set `max_tokens` generously when thinking is on.
- **Incompatible features:** Citations ("The API returns a 400 error if citations are enabled with `output_config.format`") and message prefilling. Grammars "apply only to Claude's direct output, not to tool use calls, tool results, or thinking", so thinking and tools can coexist with a constrained final answer.

## 7. Web search for the liquid-density lookup

Sources: [AI Gateway Web Search](https://vercel.com/docs/ai-gateway/models-and-providers/web-search) (updated 2026-11-18) and [Anthropic Messages advanced](https://vercel.com/docs/ai-gateway/sdks-and-apis/anthropic-messages-api/advanced).

**Option 1: AI Gateway server tools (any model, any provider).**

- **How it works:** on Chat Completions, add one tool to `tools`. AI Gateway runs the search, adds the results to the model's context, and returns the final answer in the same response.
  - Tool types: `vercel:parallel_search`, `vercel:exa_search`, `vercel:perplexity_search`, `vercel:tako_search`, `vercel:browserbase_search` and `vercel:deepseek_search`. There are also fetch tools: `vercel:browserbase_fetch` and `vercel:deepseek_fetch`.
  - Static settings (such as Exa `includeDomains`) go in `config`.
  - `tool_choice: "required"` forces a search; `"auto"` lets the model decide.
  - Search counts are reported in `provider_metadata.gateway.gatewayToolCalls`.
- **Pricing:**

  | Tool | Price |
  |---|---|
  | Parallel | $5 per 1,000 (≤10 results). **`fast` mode free through 2027-01-31**, set with `"mode": "fast"` in `config`. |
  | Exa | $7 per 1,000 (`auto` / `fast`), $4 per 1,000 (`instant`) |
  | Perplexity | $5 per 1,000 |
  | Tako | $7 per 1,000 |
  | Browserbase | $7 per 1,000 |

- **API surfaces:** documented for Chat Completions and the TypeScript AI SDK. The docs show the Messages API using Anthropic's native tool instead and don't say whether `vercel:*` tools work on `/v1/messages`. **If the gateway tools are wanted, the lookup call should use Chat Completions.**

**Option 2: Anthropic's native web search** (`{"type": "web_search_20250305", "name": "web_search", "max_uses": N}` on the Messages API).

- **Price:** "Pricing for provider-specific web search tools depends on the model". The catalog shows `web_search: 0.01` per search on `anthropic`, `claudeaws` and `vertexAnthropic`, and **0 / not tagged on `bedrock`**. Pinning `providerOptions.gateway.only` to providers other than Bedrock (or an `order`) would be needed to guarantee it.
- **Parameters:** `max_uses`, `allowed_domains`, `blocked_domains` and `user_location` (from the AI SDK docs; the native tool takes the same names).
- **Tool versions:** the gateway docs only show the `web_search_20250305` version. Whether `web_search_20260209` (dynamic filtering) passes through isn't documented.

**Combining web search with strict JSON output:**

- **Native Anthropic search:** same risk as found in [liquid-density-lookup.md](liquid-density-lookup.md) §3. Anthropic says structured outputs return 400 when citations are enabled, and web-search results always carry citations. Whether that rule covers web-search citations isn't stated. Untested.
- **Gateway server tools:** the gateway injects results into the model's context itself. Anthropic's citation blocks are probably never produced, so the 400 risk probably doesn't apply. **But no doc says `vercel:*` tools can be combined with `response_format: json_schema`.** Untested.
- **Recommendation:** unchanged from ticket 13 (A + C). Keep the parse call free of search. If a lookup is wanted for an unknown liquid, use a separate small Chat Completions call with `vercel:parallel_search` (`mode: "fast"`, free for now), or Exa with `includeDomains`, and parse the short answer with Pydantic. One test call would settle whether search plus `json_schema` can share a request.

## 8. Provider routing, fallbacks and rate limits

Sources: [Provider Routing and Fallbacks](https://vercel.com/docs/ai-gateway/models-and-providers/provider-options) (updated 2026-12-02), [FAQ](https://vercel.com/docs/ai-gateway/faq), [Rate Limits](https://vercel.com/docs/ai-gateway/rate-limits).

- **Default routing:** with no configuration, providers are ordered "by each model's default priority, adjusted for recent provider health". The gateway "fails over to other providers serving the same model when one is unavailable".
- **Visibility:** every attempt is shown in Logs (kept 30 days). Prompts and responses are not logged.
- **`providerOptions.gateway` options:**
  - `order`: preferred providers, still with failover.
  - `only`: hard filter, no failover, free per request.
  - `sort`: `cost`, `ttft` or `tps`.
  - `models`: fallback models. Not wanted here, since the project is Haiku-only.
  - `sessionId` / `sessionAffinity`: keeps the prompt cache warm on one provider.
  - `caching: "auto"`.
  - `zeroDataRetention`: per request, free on Pro or with purchased credits.
  - `providerTimeouts`: BYOK only.
- **Recommendation:** leave default routing on. Haiku 5.5 is identically priced on all 4 providers and all support structured outputs.
  - Note the gaps: Bedrock caps output at 64k (irrelevant here) and has no native web search. Vertex showed 88.9% uptime over the last day on 2026-12-05, which is why failover matters.
  - Pin with `only`/`order` only for the native-web-search call, if that is ever used.
- **Rate limits:**
  - The free tier has lower per-model limits. "The paid tier removes the free tier's limits."
  - Upstream provider limits still apply.
  - No numbers are published: "Limits can change, so this page describes behavior rather than fixed numbers."
  - A single Author publishing occasionally won't come near them. Handle `429` with `retry-after`.

## 9. Prompt caching and reasoning effort

**Prompt caching:**

- **Explicit:** `cache_control: {type: "ephemeral"}` passes through to Anthropic, Vertex and Bedrock ([Messages API → Prompt caching](https://vercel.com/docs/ai-gateway/sdks-and-apis/anthropic-messages-api)).
- **Automatic:** `providerOptions.gateway.caching: "auto"` adds the breakpoints for you ([FAQ](https://vercel.com/docs/ai-gateway/faq)).
- **TTL:** 5 minutes, refreshed on each hit.
- **Prices** for Haiku 5.5: cache write $0.125/MTok (1.25×), read $0.01/MTok (0.1×).
- **Minimum size:** 512 tokens for Haiku 5.5 ([openrouter-haiku.md](openrouter-haiku.md) §1).
- **Verdict:** as before, it saves fractions of a cent per publish. Not worth the effort in v1, though `caching: "auto"` is a one-line opt-in.

**Reasoning effort** ([Anthropic reasoning on AI Gateway](https://vercel.com/docs/ai-gateway/models-and-providers/reasoning/anthropic), [Messages extended thinking](https://vercel.com/docs/ai-gateway/sdks-and-apis/anthropic-messages-api/reasoning), [Chat Completions reasoning](https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions/reasoning)):

- **How to set it:**
  - Messages: `thinking: {type: "adaptive"}` plus `output_config.effort`.
  - To disable thinking: `thinking: {type: "disabled"}`.
  - Chat Completions: `reasoning: {effort: ...}` or `reasoning_effort`. The gateway maps it to adaptive thinking. It can't be combined with `reasoning.max_tokens`.
- **Effort values:** Haiku 5.5's catalog lists `none` through `max`.
- **Billing:** "You're charged for the full thinking tokens", even when only a summary or nothing is returned. Thinking tokens bill as output.
- **Defaults:** omitting `thinking` "delegates to the model's default". Per Anthropic, Haiku 5.5 thinks adaptively by default at `medium` ([openrouter-haiku.md](openrouter-haiku.md) §1). **Always set effort explicitly.** `low` is a sensible start for parsing; `none` might be enough for Revisions.

## 10. Cost per publish

The assumptions are the same as [openrouter-haiku.md](openrouter-haiku.md) §8: a ~1,500-token recipe on the newer tokenizer, with `low` effort thinking.

| Call | Input tokens | Output tokens (incl. thinking) |
|---|---|---|
| Parse | ~3,000 | ~2,500 |
| Revision: Beginner | ~3,000 | ~3,500 |
| Revision: Expert | ~3,000 | ~2,000 |
| **Total** | **~9,000 → $0.0009** | **~8,000 → $0.0040** |

- **Base estimate: about $0.005 per publish**, roughly 200 publishes per dollar. There is no gateway markup. Card processing fees on the credit purchase come on top; the rate isn't published.
- **Pessimistic case** (default `medium` effort, 3× the output): about $0.013, call it under 2¢.
- **With thinking off** (`none`) for Revisions: closer to $0.003.
- **Optional unknown-liquid lookup** (separate call, only for liquids not yet cached):
  - Parallel `fast`: $0 until 2027-01-31, then $0.005 per search, plus a few thousand input tokens (~$0.0005).
  - Anthropic native search: $0.01 per search plus tokens.
- **Budget:** $5–10 of credits covers more than a thousand publishes. The credits expire after a year, so small top-ups are better.

## Gotchas for the build

1. **Buy credits before the first Haiku call.** The free tier excludes Claude, so a fresh team gets a `403` that names the free tier. Buying is one-way: the monthly free credit goes away.
2. **Use the right base URL for each SDK.** `anthropic` takes `https://ai-gateway.vercel.sh` with no `/v1`; `openai` takes `https://ai-gateway.vercel.sh/v1`. Model ids keep the `anthropic/` prefix with a dot version: `anthropic/claude-haiku-5.5`.
3. **Don't send `temperature`** (the catalog says `temperature: false`). **Always set effort explicitly.** Set `max_tokens` high enough for thinking plus JSON, and check `stop_reason` before parsing.
4. **Check the Recipe schema against Anthropic's limits early:** 24 optional parameters, 16 union-typed parameters, and the grammar-size limit. Keep Pydantic validation anyway.
5. **With OIDC, read `x-vercel-oidc-token` per request.** It rotates in under an hour. An API key with a key budget is simpler.
6. **Set a budget**, either on the API key or the project. Handle `402` (out of money or over budget) separately from `429` (rate limit, so retry).
7. **Keep web search out of the strict-schema parse call.** If it's needed, use a separate Chat Completions call with `vercel:parallel_search` (`mode: "fast"`). Native Anthropic search isn't served by Bedrock.

## Open questions

- **Free credit amount:** the dollar value of the monthly free credit isn't published. It doesn't matter for Haiku, which can't use it.
- **Card processing fee:** the rate and any minimum purchase aren't published.
- **Strict JSON on Chat Completions:** whether `response_format: json_schema` maps to Anthropic's native `output_config.format` for Claude isn't documented. This is moot if we use the Messages API.
- **Search plus strict JSON:** whether the `vercel:*` server tools, or native `web_search`, can share a request with strict JSON output is untested. A single cheap test call would settle it.
- **Gateway search tools on the Messages API:** whether `vercel:*` server tools work on `/v1/messages` isn't documented.
