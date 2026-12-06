# Research: calling Claude Haiku through OpenRouter

Ticket: [04 — How do we call Haiku through OpenRouter?](../issues/04-openrouter-haiku.md)
Researched: 2026-12-05. Sources are first-party: OpenRouter's live models API and docs, and Anthropic's model docs. No account was created and no paid call was made.

## TL;DR

- **Model:** `anthropic/claude-haiku-5.5` (Claude Haiku 5.5, released 2026-10-07; Anthropic's current Haiku). Pin this id. The `~anthropic/claude-haiku-latest` alias also exists, but it moves when a new Haiku ships.
- **Price:** $0.10 per million input tokens and $0.50 per million output tokens for prompts up to 100k tokens. This matches Anthropic's list price because OpenRouter adds **no markup on tokens**. OpenRouter's fee is charged when buying credits: **5.5% by card (minimum $0.80)** or 5% in crypto.
- **Structured output:** supported. Send `response_format: {type: "json_schema", json_schema: {name, strict: true, schema}}` and set `provider.require_parameters: true`, because 2 of the 5 Haiku 5.5 providers don't list `structured_outputs`.
- **Python client:** the OpenAI SDK with `base_url="https://openrouter.ai/api/v1"`, or OpenRouter's own `openrouter` package.
- **Rate limits:** paid models have no platform-level request cap. The only brake is an "in-flight budget" tied to credit balance, which a single Author will not hit.
- **Cost per publish** (1 parse call + 2 Revision calls): about **$0.006**, or about $0.0065 with the card fee. That is roughly 150 publishes per dollar.

## 1. Current Haiku models and ids

| OpenRouter id | What it is | Context / max out | Input / output $ per MTok |
|---|---|---|---|
| `anthropic/claude-haiku-5.5` | Claude Haiku 5.5 (current) | 1M / 128k | $0.10 / $0.50 (≤100k-token prompts); $0.50 / $2.50 (>100k) |
| `anthropic/claude-haiku-5.5:batch` | Batch variant (async) | 1M / 128k | $0.05 / $0.25 |
| `~anthropic/claude-haiku-latest` | Alias that always points at the newest Haiku (currently 5.5) | 1M / 128k | Billed at the rate of whichever model serves the request |
| `anthropic/claude-haiku-4.5` | Previous Haiku | 200k / 64k | $1 / $5 |

Sources: OpenRouter models API `GET https://openrouter.ai/api/v1/models` (fetched 2026-12-05); [Haiku Latest page](https://openrouter.ai/~anthropic/claude-haiku-latest).

Anthropic's side ([Haiku 5.5 overview](https://platform.claude.com/docs/en/models/haiku-5-5/overview), [models overview](https://platform.claude.com/docs/en/about-claude/models/overview)):
- Haiku 5.5 is Anthropic's "Latest" Haiku, released October 7, 2026, with retirement not sooner than October 7, 2027. The native id is `claude-haiku-5-5`.
- Anthropic positions it for classification, extraction and routing, which fits both the parse call and the Revision rewrites.
- **Adaptive thinking is on by default**, with default effort `medium`.
- **Omit `temperature`, `top_p` and `top_k`.** OpenRouter's parameter list for 5.5 doesn't include them either.
- 5.5 uses the newer tokenizer, so the same text counts as about 30% more tokens than on Haiku 4.5.
- The minimum cacheable prompt is 512 tokens.

## 2. Pricing and OpenRouter's fee

- **Tokens:** OpenRouter's per-token prices for Haiku 5.5 match Anthropic's list prices on every provider, and its FAQ says there is "no markup on inference pricing" ([FAQ](https://openrouter.ai/docs/faq); per-endpoint prices from `GET /api/v1/models/anthropic/claude-haiku-5.5/endpoints`).
- **Tiered pricing:** prompts over 100k tokens cost 5× more. Recipe prompts will be a few thousand tokens, so that tier never applies.
- **Credit purchase fee:** card 5.5% with a $0.80 minimum; crypto 5% with no minimum. Example: $10 of credit costs $10.80 by card. ([FAQ](https://openrouter.ai/docs/faq))
- **Credits are prepaid and can expire.** Unused credits may expire one year after purchase.
- **BYOK** (using our own Anthropic key) has no fee up to $25k a month on pay-as-you-go. It doesn't apply here, since the project uses OpenRouter credits.
- **Reasoning (thinking) tokens are billed as output tokens** ([reasoning tokens](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)). Haiku thinks by default, so this is the main cost lever: see §8.

## 3. Structured output, JSON schema and tool calling

- `anthropic/claude-haiku-5.5` lists `response_format`, `structured_outputs`, `tools` and `tool_choice` among its supported parameters (models API).
- **Support differs by provider** (endpoints API, fetched 2026-12-05):

  | Provider | `structured_outputs` | `tools` |
  |---|---|---|
  | Anthropic | yes | yes |
  | Google Vertex | yes | yes |
  | Azure | yes | yes |
  | Amazon Bedrock | **no** | yes |
  | Claude Platform on AWS | **no** | yes |

- **How to request it** ([structured outputs](https://openrouter.ai/docs/features/structured-outputs)):
  - On Chat Completions, send `response_format: {type: "json_schema", json_schema: {name, strict: true, schema}}`.
  - In the schema, set `additionalProperties: false` and add a `description` to each field.
  - Set `provider: {require_parameters: true}`, which routes only to endpoints that support every parameter in the request.
- **Caveats:**
  - Strictness varies by provider. Some providers treat the schema as a strong hint rather than a guarantee, so the backend should still validate responses (for example with Pydantic).
  - Strict modes may not support every JSON Schema feature.
  - The optional "Response Healing" plugin can repair malformed JSON on non-streaming requests.
- **Tool calling** (forcing a single tool call with `tool_choice`) works on all 5 providers. It is a fallback if `json_schema` gives trouble.

## 4. Python client

From the [quickstart](https://openrouter.ai/docs/quickstart):

- **OpenAI SDK (`openai`)** with `base_url="https://openrouter.ai/api/v1"` and the OpenRouter key. This is the most widely used option. Pass OpenRouter-only fields such as `provider` and `reasoning` through `extra_body=`. Both the Chat Completions and Responses APIs are supported.
- **OpenRouter SDK:** `pip install openrouter`, then `from openrouter import OpenRouter`.
- **Optional headers:** `HTTP-Referer` (site URL) and `X-OpenRouter-Title` (site name). These are only for OpenRouter's public leaderboard.

Sketch for the FastAPI backend (not run):

```python
client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"])
resp = client.chat.completions.create(
    model="anthropic/claude-haiku-5.5",
    messages=[{"role": "system", "content": PARSE_PROMPT}, {"role": "user", "content": free_text}],
    response_format={"type": "json_schema", "json_schema": {"name": "recipe", "strict": True, "schema": RECIPE_SCHEMA}},
    extra_body={"provider": {"require_parameters": True}, "reasoning": {"effort": "low"}},
)
```

## 5. Rate limits, credits and payment

From [limits](https://openrouter.ai/docs/api-reference/limits):

- **Request caps:** paid model variants have **no platform-level request cap**. Throughput is limited only by an "in-flight budget": a fraction of the current credit balance, up to a fixed ceiling. The page doesn't publish the threshold or ceiling values.
- **402 errors:**
  - A `402` with `limit_source: openrouter_in_flight_budget` means the in-flight budget is temporarily full. Wait for the `Retry-After` header, then retry.
  - A negative balance also produces `402` errors. Top up credits to restore access.
- **Extra keys don't help.** Capacity is governed globally, so more accounts or keys don't raise limits.
- **Check a key's limits and usage** with `GET https://openrouter.ai/api/v1/key`. A per-key spending `limit` can be set, which is useful as a safety cap on the production key.
- **Payment:** credits are prepaid (§2). The Author adds a payment method and buys credits; usage draws them down.

## 6. Provider routing (Anthropic vs Bedrock vs Vertex)

From [provider routing](https://openrouter.ai/docs/features/provider-routing):

- **Default routing:** OpenRouter load-balances across providers. It weighs effective price, throughput, latency, 429 rates, reliability and tool-call quality, then picks one at random weighted by those shares.
- **Automatic retries:** failed requests are retried on the remaining providers, which gives some resilience during outages.
- **Haiku 5.5 providers:** Anthropic, Google Vertex, Azure, Amazon Bedrock and Claude Platform on AWS. All are priced identically.
- **`provider` object options:**
  - `order`: try these providers first, in sequence.
  - `only`: allowlist.
  - `ignore`: denylist.
  - `allow_fallbacks`: default `true`.
  - `require_parameters`: route only to providers that support every parameter in the request.
  - `data_collection: "deny"`: skip providers that store user data.
  - `zdr`: route only to Zero Data Retention endpoints.
  - `sort`: by price, throughput or latency.
- **Recommendation:** use `require_parameters: true` and leave fallbacks on. Using `only: ["anthropic"]` would trade outage resilience for consistency.

## 7. Prompt caching

From [prompt caching](https://openrouter.ai/docs/features/prompt-caching):

- **Supported for Claude on all 5 providers.**
  - Automatic mode: add one top-level `cache_control`.
  - Explicit mode: put `cache_control` on up to 4 content blocks.
- **TTL:** 5 minutes by default; a 1-hour option is available.
- **Pricing relative to the base input price:** 5-minute writes cost 1.25×, 1-hour writes cost 2×, reads cost 0.1×.
- **Minimum size:** 512 tokens for Haiku 5.5.
- **Sticky routing** keeps later requests on the same provider so the cache stays warm. It is skipped if you set a manual `order`.
- **Relevance here:** caching could help a little if the two Revision calls share a long system prompt plus the Hobbyist recipe as a prefix. At about $0.0003 of input per publish, it isn't worth the complexity in v1.

## 8. Cost estimate per publish

Assumptions:
- A typical recipe is about 600–900 words of free text, or roughly 1,500 tokens on the newer tokenizer.
- Thinking at `low` effort adds roughly 500–1,000 output tokens per call. It is billed as output.

| Call | Input tokens | Output tokens (incl. thinking) |
|---|---|---|
| Parse (system prompt + schema + free text → structured Recipe) | ~3,000 | ~2,500 |
| Revision: Beginner (prompt + Hobbyist Recipe → longer steps) | ~3,000 | ~3,500 |
| Revision: Expert (prompt + Hobbyist Recipe → concise steps) | ~3,000 | ~2,000 |
| **Total** | **~9,000 → $0.0009** | **~8,000 → $0.0040** |

- **Base estimate:** about $0.005 per publish, or **about $0.006 with the 5.5% card fee**. Call it under 1¢.
- **Pessimistic case** (default `medium` effort with heavy thinking, 3× the tokens): still about 2¢ per publish.
- **Budget:** $10 of credits ($10.80 by card) covers well over a thousand publishes.
- **Batch variant:** `:batch` halves the price, but asynchronous batching doesn't fit an interactive publish flow, so it isn't worth it.

## Gotchas for the build

1. **Pin `anthropic/claude-haiku-5.5`.** Don't send `temperature`, `top_p` or `top_k`; Haiku 5.5 rejects or ignores them.
2. **Always send `require_parameters: true` with `json_schema`.** Otherwise a request can land on Bedrock or Claude Platform on AWS, which don't advertise `structured_outputs`.
3. **Validate every response server-side with Pydantic.** Strict-schema enforcement isn't guaranteed on every endpoint.
4. **Thinking is on by default and billed as output.** Set `reasoning.effort` explicitly (`low` is probably enough for parsing and rewording). Set `max_tokens` generously so thinking doesn't truncate the JSON.
5. **Handle `402` errors with `Retry-After`.** This covers both the in-flight budget and an empty balance. Set a per-key spend `limit`.
6. **Credits can expire after a year.** Buy small top-ups ($10 is plenty). Note that the $0.80 card minimum fee makes $5 purchases relatively expensive (16%).
