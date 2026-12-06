# Can the parse look up liquid densities via OpenRouter web search?

Type: research
Status: resolved
Blocked by: 

## Question

The parse must convert liquid volumes (other than water) to grams by looking up density on the web. Through OpenRouter with Haiku: what web-search options exist (OpenRouter's `web` plugin / `:online` models, Anthropic's server-side web search tool via OpenRouter), what they cost per call, whether they work together with strict `json_schema` structured output, and how reliable sources are for densities (e.g. King Arthur's ingredient weight chart as a preferred source). Recommend an approach and estimate added cost/latency per publish.

## Answer

**Options.** On OpenRouter, web search now means the `openrouter:web_search` server tool, which is in beta. It works on Chat Completions through `tools`. The `web` plugin and the `:online` suffix are deprecated. For Haiku 5.5, only the Anthropic and Claude Platform on AWS endpoints run Anthropic's native search, at **$0.01 per search**. The other endpoints fall back to Exa at $0.007. Result text is billed as input tokens on top, a fraction of a cent.

**Cost and latency per publish.** Searching inside the parse would add about $0.01–0.03 and 3–10 s per publish. That is 2–6× today's ~$0.006 publish.

**Strict `json_schema`.** Combining web search with strict `json_schema` in one call is **undocumented and untested**. Anthropic returns a 400 when citations are used with structured outputs, and web search always produces citations. Also, only the Anthropic endpoint has both native search and `structured_outputs`.

**Sources.** King Arthur's chart covers most baking liquids: milk, cream, buttermilk, honey, maple, molasses, corn syrup, agave, and vegetable, olive and coconut oils. It does **not** cover date syrup. Its liquids follow a 227 g/cup (8 oz) convention rather than true density. Web results for long-tail liquids like date syrup come mostly from SEO converter sites, at about 20–21 g/tbsp.

**Options for the Author:**
- (A) A curated density table seeded from King Arthur, with no search. $0, no added latency.
- (B) Web search inside the parse call. Riskiest on schema compatibility.
- (C) A separate web lookup only for liquids not in the table, with the result cached. About $0.01–0.02 and a few seconds the first time each new liquid appears, then free. Doesn't touch the strict parse.
- (D) Haiku's own knowledge. $0, but unverifiable.

The research leans **A + C**. The decision is the Author's, including which density convention to use: King Arthur's weights or true density.

[findings](../research/liquid-density-lookup.md)
