# Research: looking up liquid densities during the parse

Ticket: [13 — Can the parse look up liquid densities via OpenRouter web search?](../issues/13-liquid-density-lookup.md)
Researched: 2026-12-05. Sources are first-party: OpenRouter docs and its live endpoints API, Anthropic's platform docs, and King Arthur's ingredient weight chart. No account was created and no paid call was made, so nothing here has been tested end to end.

## TL;DR

- **Web search on OpenRouter now means the `openrouter:web_search` server tool.** The `web` plugin and the `:online` suffix are both **deprecated**. The server tool works on Chat Completions and the Responses API through the `tools` array. It is still in **beta**.
- **Cost per search with Haiku 5.5:** native Anthropic search is **$0.01 per search**, plus the result text billed as input tokens. Exa search, used where native search isn't available, is $0.007 per search. Both are small in absolute terms, but one or two searches would **double to quintuple** the current ~$0.006 cost of a publish.
- **Native search runs only on 2 of Haiku 5.5's 5 providers:** Anthropic and Claude Platform on AWS. Our `require_parameters` routing for strict `json_schema` allows only Anthropic, Vertex and Azure. **Only the Anthropic endpoint has both**, so Vertex and Azure would quietly use Exa instead.
- **Using web search and strict `json_schema` in the same call is undocumented and untested.** No OpenRouter page says whether the two work together. Anthropic says structured outputs return a 400 error when *citations* are enabled, and its web search tool always produces citations. It is unclear whether that rule covers web search citations. Treat the combination as a risk until one test call settles it.
- **King Arthur's chart covers most baking liquids but not date syrup.** Coverage includes milk, buttermilk, cream, honey, maple, corn syrup, molasses, agave, vegetable, olive and coconut oils, and vanilla. Date syrup, golden syrup and melted butter are missing. KA's liquid values also follow a **"1 cup ≈ 227 g" (8 oz) convention**, including water and milk. That doesn't match a true-density conversion such as water at 1 g/ml, which gives ~237 g/cup.
- **The options, framed for the Author to decide:**
  - (A) A curated density table seeded from King Arthur, with no web search.
  - (B) Web search inside the parse call.
  - (C) A separate lookup call that runs only when a liquid isn't in the table, with the result cached.
  - (D) Haiku's own knowledge, with no lookup.
  - **Leaning (A) plus (C):** zero cost and latency for known liquids, about $0.01–0.02 and a few seconds the first time an unknown liquid appears, and no risk to the strict-schema parse.

## 1. Web search options on OpenRouter

### 1a. `openrouter:web_search` server tool (current)

Sources: [Web Search server tool](https://openrouter.ai/docs/guides/features/server-tools/web-search) and [Server Tools overview](https://openrouter.ai/docs/guides/features/server-tools).

- **How to enable it:** add `{"type": "openrouter:web_search", "parameters": {...}}` to `tools`. The model decides whether to search and may search 0 to N times. OpenRouter runs the searches server-side and loops until the model answers.
- **Which APIs:** works on both Chat Completions and Responses. OpenRouter's plugin page says the server tool "works with both the Chat Completions and Responses APIs via the `tools` array" ([llms-full.txt](https://openrouter.ai/docs/llms-full.txt)).
- **Parameters:**
  - `engine`: `auto`, `native`, `exa`, `firecrawl`, `parallel` or `perplexity`.
  - `max_results`: default 5.
  - `max_uses`: forwarded to Anthropic as its native `max_uses`.
  - `max_total_results`.
  - `search_context_size`: `low`, `medium` or `high`.
  - `max_characters`.
  - `allowed_domains` / `excluded_domains`: mutually exclusive on Anthropic native.
  - `user_location`.
- **Loop budget:** the top-level `max_tool_calls` defaults to 30, which is also the maximum. `stop_server_tools_when` can add spend or step caps.
- **Usage reporting:** usage comes back in `usage.server_tool_use_details.web_search_requests`.
- **Status:** the docs say: "Server tools are currently in beta. The API and behavior may change."
- **Engine selection under `auto`:** uses native provider search where the endpoint has it, otherwise Exa.
- **Which endpoints have native search:** the live endpoints API (`GET /api/v1/models/anthropic/claude-haiku-5.5/endpoints`, fetched 2026-12-05) reports `native_tools`:

  | Provider | native `openrouter:web_search` | native `openrouter:web_fetch` | `structured_outputs` |
  |---|---|---|---|
  | Anthropic | `web_search_20260209` | `web_fetch_20260209` | yes |
  | Claude Platform on AWS | `web_search_20260209` | `web_fetch_20260209` | no |
  | Google Vertex | — (falls back to Exa) | — | yes |
  | Azure | — (falls back to Exa) | — | yes |
  | Amazon Bedrock | — (falls back to Exa) | — | no |

  Every endpoint lists `pricing.web_search = 0.01`, meaning $0.01 per native search.
- **Doc gap:** the web search doc's list of native Anthropic models still reads "Claude 3.5 Haiku, Claude 3.7 Sonnet, Claude 4 and later (all Opus/Sonnet variants)". It doesn't name Haiku 5.5, but the endpoints API confirms Haiku 5.5 has native search on Anthropic.

### 1b. `web` plugin and `:online` suffix (deprecated)

- **Deprecated:** both are deprecated in favor of the server tool ([server tools overview](https://openrouter.ai/docs/guides/features/server-tools); [plugin page](https://openrouter.ai/docs/guides/features/plugins/web-search)).
- **Behavior:** the plugin always runs exactly one search per request, before the model sees the prompt, and has no total-results cap. `:online` is shorthand for the plugin.
- **Verdict:** don't build on it.

### 1c. `openrouter:web_fetch` server tool

Source: [Web Fetch server tool](https://openrouter.ai/docs/guides/features/server-tools/web-fetch).

- **What it does:** fetches a known URL; no search involved. Engines are `auto`, `native`, `exa`, `openrouter`, `firecrawl` and `parallel`. Parameters include `allowed_domains`, `max_uses` and `max_content_tokens`.
- **Pricing:**
  - `openrouter` engine: **free**.
  - Exa and Parallel: $1 per 1,000 fetches.
  - Firecrawl: $2.50 per 1,000.
  - Native: passed through from the provider.
  - Tokens for the fetched content are billed on top in every case.
- **Relevance here:** it can fetch the King Arthur chart page directly. That page has ~330 entries, which is likely tens of thousands of characters (not measured). At Haiku's $0.10/MTok input price that is well under 1¢ per fetch, but it adds latency on every call. A snapshot taken at build time is simpler (§5).

## 2. Pricing per search

| Path | Per-search fee | Plus |
|---|---|---|
| Anthropic native (via OpenRouter, Haiku 5.5) | **$0.01** (endpoints API `pricing.web_search`; matches Anthropic's "$10 USD per 1,000 searches" ([web search tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool))) | Result content billed as input tokens. Failed searches aren't billed. |
| Exa `instant` / `fast` / `auto` | $0.007 (up to 10 results) | Highlights of ~2–4k chars per result billed as input tokens |
| Parallel `turbo` / `fast` | $0.001 | Same |
| Parallel `basic` (default) | $0.005 | Same |
| Perplexity | $0.005 | Same |
| Firecrawl | $0.005 + $0.0125 per result | Same |

Source: [web search server tool](https://openrouter.ai/docs/guides/features/server-tools/web-search).

**Token cost of results:** with 5 results at a few thousand characters each, that is roughly 3–10k input tokens per search. At $0.10/MTok this comes to about $0.0003–0.001, so the search fee dominates the cost.

## 3. Compatibility with strict `json_schema`

This is the biggest open risk.

- **OpenRouter:** neither the server-tool pages nor the structured-outputs guide say whether `openrouter:web_search` can be combined with `response_format: {type: "json_schema", strict: true}`. Server tools are documented to work "alongside your own user-defined tools", but `response_format` isn't mentioned.
- **Anthropic** ([structured outputs → Feature compatibility](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)):
  - Structured outputs are **incompatible with Citations**: "The API returns a 400 error if citations are enabled with `output_config.format`."
  - Web search citations "are always enabled" ([web search tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool)).
  - The structured-outputs page also says grammars "apply only to Claude's direct output, not to tool use calls, tool results, or thinking". That suggests server tool calls could coexist with a constrained final answer.
  - Whether the Citations restriction applies to web-search citations is **not stated**. This can be settled with one cheap test call (well under 2¢).
- **Dynamic filtering:** OpenRouter maps native search to `web_search_20260209`, which uses dynamic filtering by default. That means Claude runs the search from inside code execution, with no extra charge beyond tokens. This adds moving parts to the parse call. Anthropic notes that dynamic filtering makes the tool ineligible for ZDR by default.
- **Routing:** with `require_parameters: true` (needed for `json_schema`), eligible endpoints are Anthropic, Vertex and Azure. Only Anthropic searches natively; Vertex and Azure would use Exa. Search quality and citation format would then vary by which provider served the request, unless routing is pinned with `provider.only: ["anthropic"]`. Pinning gives up the outage fallback (see [ticket 04 findings](openrouter-haiku.md) §6).
- **Ways around it:**
  1. Keep the parse call free of web search and do the lookup in a separate call (Option C below). That call can return its answer as a forced function call (`tool_choice`) or as short text that the backend parses, so no `json_schema` is needed there.
  2. Run the parse with web search but without `response_format`, then validate and repair the output with Pydantic. This loses the strict guarantee ticket 04 relied on.

## 4. Latency

- **Search backends (from OpenRouter's tables):**
  - Exa `auto`: ~1 s; `fast`: ~450 ms; `instant`: ~250 ms.
  - Parallel `basic`: ~1 s; `turbo`: ~200 ms.
- **Anthropic native search:** no published latency.
- **Model rounds:** each search adds another model round. Haiku reads the results and either searches again or answers, so a realistic total is **~2–5 s per search** (estimate, not measured).
- **Dynamic filtering:** adds a code-execution step on top of that.
- **Typical recipe:** a recipe with 2 unknown liquids searched inside the parse might add ~5–10 s. That fits easily within Vercel's 300 s limit, but the Author would notice it.

## 5. How reliable are the sources? King Arthur's chart

Source: [King Arthur ingredient weight chart](https://www.kingarthurbaking.com/learn/ingredient-weight-chart), fetched 2026-12-05.

- **Size:** about 330 entries in volume / ounces / grams.
- **Liquids present:**

  | Ingredient | Volume | Grams |
  |---|---|---|
  | Water | 1 cup | 227 |
  | Milk (fresh) | 1 cup | 227 |
  | Buttermilk | 1 cup | 227 |
  | Heavy cream (also light cream, half & half) | 1 cup | 227 |
  | Sour cream | 1 cup | 227 |
  | Yogurt | 1 cup | 227 |
  | Honey | 1 tbsp | 21 |
  | Maple syrup | ½ cup | 156 |
  | Molasses | ¼ cup | 85 |
  | Corn syrup | 1 cup | 312 |
  | Agave syrup | ¼ cup | 84 |
  | Vegetable oil | 1 cup | 198 |
  | Olive oil | ¼ cup | 50 |
  | Coconut oil | ½ cup | 113 |
  | Vanilla extract | 1 tbsp | 14 |
  | Evaporated milk | ½ cup | 113 |
  | Sweetened condensed milk | ¼ cup | 78 |

- **Missing:** date syrup, golden syrup, and melted butter as its own entry (butter appears by volume).
- **Caveats on the page:**
  - It recommends weighing with a scale.
  - It notes that gram amounts may differ slightly from those in KA recipes because of rounding.
- **Gotcha: the 227 g/cup convention.** KA treats a cup of water, milk, cream and so on as 8 oz = 227 g. True densities are higher: water is ~237 g per US cup, and milk is ~240–245 g. KA's oil values are also lower than true density: vegetable oil 198 g/cup versus ~218 g from 0.92 g/ml.
  - KA's numbers reflect its own measuring convention, not lab density.
  - Mixing KA values with a physics-based water conversion would be inconsistent.
  - The Author needs to pick one convention: "KA weights" or "true density".
- **Date syrup on the open web:** a test search returned mostly SEO unit-converter sites (bakingunits.pages.dev, numericano.pages.dev, howmany.wiki) plus nutrition-label aggregators (ReciPal).
  - These give ~20–21 g/tbsp (~320–340 g/cup, density ~1.35 g/ml).
  - One dietitian recipe (eatright.org) lists a 15 g tablespoon serving.
  - None is a primary or authoritative source. Web search can find *a* number for long-tail liquids, but not a trustworthy one, and different searches may return different values.

## 6. Options and per-publish cost

Baseline publish cost from ticket 04: ~$0.006. The figures below assume a recipe with 1–2 non-water liquids.

| Option | How it works | Added cost per publish | Added latency | Strict `json_schema` | Reliability |
|---|---|---|---|---|---|
| **A. Curated density table** | Snapshot KA's liquid rows (plus a few hand-added, like date syrup) into a table in code or Postgres. The parse outputs volume, unit and a normalized ingredient name; the backend converts. | $0 | ~0 | Unaffected | Consistent and auditable. Liquids not in the table need a fallback. |
| **B. Web search inside the parse call** | Add `openrouter:web_search` (`max_uses` ~3, optionally `allowed_domains: ["kingarthurbaking.com"]`) to the parse request. | ~$0.01–0.03 (1–3 searches + result tokens): **≈2–6× the publish** | ~+3–10 s | **Unverified.** Possible 400 from the citations rule; Vertex/Azure fall back to Exa. | Varies from search to search; long-tail results come from SEO converter sites. |
| **C. Lookup only for liquids not in the table** | The parse (strict schema, no search) flags liquids missing from A's table. A separate small call with web search returns grams per cup and a source URL, and the result is cached in a `densities` table, ideally for the Author to confirm. | ~$0.01–0.02 per *new* liquid, then $0 | ~+3–5 s, first time only | Unaffected (the lookup call doesn't need `json_schema`) | Lets the Author review new values once; cost tends to zero over time. |
| **D. Haiku's own knowledge** | Ask the parse to output grams directly, without lookup. | $0 | 0 | Unaffected | Unverifiable; the model may make values up for long-tail liquids. |
| **E. Fetch KA chart on every parse** | Use `openrouter:web_fetch` (free `openrouter` engine) on the KA URL each publish. | Under 1¢ in tokens (page size not measured) | ~+2–5 s | Same unknown as B | Same coverage as A, but slower and depends on KA's page layout. |

**Leaning (the Author decides):** **A + C.**

- It keeps the parse call exactly as ticket 04 designed it: strict `json_schema`, `require_parameters`, open fallbacks.
- It costs nothing for the common liquids.
- It sends only unfamiliar liquids such as date syrup to a web lookup, whose result is cached and can be reviewed.
- If the Author prefers maximum simplicity, A alone with an "ask the Author" fallback for unknown liquids avoids web search entirely.

## Gotchas for the build

1. **Use `openrouter:web_search`, not `plugins: [{id: "web"}]` or `:online`.** The latter two are deprecated, and server tools are still beta.
2. **To get Anthropic-native search, the request has to land on the Anthropic endpoint.** Under `require_parameters`, Vertex and Azure use Exa instead. Use `provider.only` to pin it if that matters.
3. **Set `max_uses` (native) or `max_tool_calls` (loop).** The loop default is 30 steps.
4. **Pick one density convention.** KA's 227 g/cup for milk and water differs from true density by ~4%.
5. **Store the source URL alongside each looked-up density** so it can be audited later.
6. **Test before committing to Option B.** Before relying on web search plus `json_schema` in one call, make a single test request to rule out the citations/structured-output 400.
