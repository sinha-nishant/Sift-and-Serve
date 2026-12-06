# How are liquid weights determined at publish?

Type: grilling
Status: resolved
Blocked by: 13, 15

## Question

Pick how the parse gets grams for liquids other than water, given the density research: a density table seeded from King Arthur, web search inside the parse, a separate cached lookup only for liquids missing from the table, or the model's own knowledge (or a combination). Also decide: King Arthur's 227 g/cup convention vs true density (and make water consistent with it), whether the Author confirms looked-up values before publish, and what happens when no density can be found (keep volume only vs block publishing).

## Comments

**2026-12-05.** The Author supplied King Arthur's Ingredient Weight Chart (`Ingredient Weight Chart.pdf`, 13 pages, dated 12/5/26), extracted to `research/king-arthur-weight-chart.json` (326 rows: item, volume, ounces, grams). Decided in the Reader page ticket: this chart is the source for (a) a volume for weight-only ingredients (so they show with grams off) and (b) liquid weights (e.g. milk 227 g/cup, olive oil 50 g/¼ cup), i.e. the KA convention, not true density. Still open here: how an ingredient line is matched to a chart row, the Author confirming matches, and what happens for items missing from the chart (e.g. date syrup).

**2026-12-05 (Author).** The LLM should search the internet; if that isn't possible, pick the most similar item in the King Arthur table.

## Answer

Prototype: `prototypes/liquid-lookup/` (`PROTOTYPE_search_lookup.py`, `PROTOTYPE_table_fallback.py`); tested live through the AI Gateway.

- **When:** only for a liquid with a volume and no weight (the parse flags it as "weight needed: <item>"). Water stays arithmetic (1 ml = 1 g). Weights the Author wrote are never replaced.
- **Step 1, web search:** one separate Haiku call per missing liquid, run after the parse and in parallel with the Revisions, so publishing takes no longer. It uses Chat Completions with the gateway's `vercel:parallel_search` tool (`mode: "fast"`, free until 2027-01-31, then about $0.005 per search) and `tool_choice: "required"`. Its strict JSON output is `{grams_per_cup, source_url, basis}`. Search and strict JSON worked together in the same call. The parse call itself stays free of search. Measured on date syrup, whole milk and olive oil: 320, 244 and 200 g/cup, 5–7 s and about $0.0013–0.002 each.
- **Step 2, table fallback:** if the search call fails (error, timeout or no usable number), a second Haiku call picks the most similar row of the King Arthur table (`research/king-arthur-weight-chart.json`). Its output is strict JSON with the row name as an enum, and it prefers the same ingredient under any wording. Measured: whole milk → Milk (fresh); date syrup → Honey; maple-agave blend → Agave syrup. About $0.0006 each.
- **Never blocks publishing:** the fallback always returns a row.
- **Convention:** search returns true densities (whole milk 244 g/cup vs King Arthur's 227). That is consistent with water's arithmetic, so there is no single 227 g/cup convention.
- **Author review:** the Publishing review shows each looked-up weight with its source (URL or "King Arthur: <row>") so the Author can correct it. Details belong to the Publishing flow ticket.

**2026-12-06 amendment (Author).** The same lookup also runs in reverse for weight-only ingredients (e.g. dark chocolate 134 g → cups): search first, then the most similar King Arthur row. One lookup, both directions; it supplies the volume shown when grams are off.

**Reopened 2026-12-06 by the AWS switch.** Bedrock's built-in Web Search supports only OpenAI GPT and Amazon Ergo models, and Claude's web search tool isn't on Bedrock. The search-first half no longer has a provider. The King Arthur fallback still works. Pending the Author's choice; see the map.

**2026-12-06, Author.** Reopening withdrawn: the Vercel AI Gateway stays, so the decision stands as written, search first via `vercel:parallel_search`. That search is free until 2027-01-31; after that it's billed, with the King Arthur fallback unchanged.
