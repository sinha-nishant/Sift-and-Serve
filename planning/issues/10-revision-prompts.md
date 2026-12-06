# How are Revisions prompted and kept faithful?

Type: prototype
Status: resolved
Blocked by: 05, 08, 15

## Question

Prototype the parse and Revision prompts on real recipes: output schema per call, how Beginner expands and Expert compresses steps, and how to guarantee Revisions never change quantities, temperatures, times or ingredient lists (structured output that only rewrites step text? post-checks?). Also pick the reasoning effort (low vs default medium) for parse and Revision calls — the main cost/latency lever, since thinking bills as output. The Recipe data model makes faithfulness checkable: a Revision must contain exactly the Hobbyist Method's set of References (it may split/merge/re-nest Steps). Check the Recipe/Revision output schemas early against Anthropic's strict-output limits (24 optional fields, 16 union/nullable fields, a complexity ceiling); split calls if needed.

## Answer

Prototyped on the Author's brownie recipe with real Haiku 5.5 calls through AI Gateway. Asset: [prototypes/revision-prompts/](../prototypes/revision-prompts/). It holds `PROTOTYPE_revision_prompts.py` (the prompts and schemas), `report.html` (the latest run), `report-v1.html` (the first run at low and medium effort), and raw outputs in `out/`.

**Call design**
- **Parse** (free text → Recipe). One call, strict `output_config.format` JSON schema.
  - The schema has **no nullable/union fields**: sentinels (`""`, `0`, `max = min`) keep it far under Anthropic's 24-optional / 16-union limits. All objects set `additionalProperties: false`.
  - References are a flat `refs` table (`id, kind, target, fraction, min, max, unit, convection`). Step text holds `{rN}` placeholders.
  - The prompt rules: preserve the Author's wording; every number and ingredient/group/Equipment mention becomes a placeholder; no digits outside placeholders.
- **Revisions**: Beginner and Expert are separate calls, run **in parallel**. Input: the Hobbyist method with placeholders plus a table of what each placeholder renders as. Output schema: `method: [{text, substeps[]}]` only.
  - Hard rules: keep every placeholder; no digits; no new instructions, settings, ingredients, techniques, or claims (explain/clarify/split/merge/cut only).
  - Beginner explains techniques and why; Expert is terse.
- **Effort**: **low, with adaptive thinking on**, for both.
  - Parse ≈ 50–70 s (~10k thinking tokens).
  - Revisions ≈ 5–30 s in parallel.
  - Publish total ≈ 1.5–2 min, ≈ $0.011, inside Vercel's 300 s limit.
  - Rejected: **medium** (slower, ~$0.015; it once hit `max_tokens` at 16k mid-JSON, and its rewrites weren't clearly better). Also rejected: **thinking disabled** (20 s, but it pointed references at the wrong ingredients, e.g. cocoa instead of chocolate, which structural checks can't catch).
  - Use generous `max_tokens` (≥ 32k) and check `stop_reason`.
- **Checks + retry**
  - Parse: placeholders all defined and all used, valid targets, no stray digits, at most one volume measure.
  - Revisions: exact same placeholder set as Hobbyist, no stray digits.
  - On failure, retry **once** with the errors fed back; if it still fails, stop and show the Author. In runs, 1 of 2 revision calls typically needed the retry, and the retry fixed it every time.
- **No automated fact-check call.** Unchecked additions (seen in the first run: "medium-low heat", a nonexistent "leavening") are handled by the stricter prompt rule plus the Author's review at publish. Evals are later (out of scope).
- **Author review matters**: a reference can be well-formed but point at the wrong item, so the publish review must make each reference's target visible.

**Model/rendering decisions from review**
- Item names exclude temperature/state words ("hot water" → item "Water", prep note "hot").
- **Equipment = predefined list only**: Standard pans + muffin tin, cookie sheet, bundt, tube, springform; food scale, stand mixer, hand mixer, food thermometer, sieve, cooling rack, parchment paper.
  - Bowls, pots, saucepans, whisks etc. are plain words in steps (not References).
  - An important tool not on the list is left as plain words and flagged to the Author to add.
- Ingredient References render the stored item name (the Author accepted e.g. "dutch-process cocoa powder").
- Amounts pluralise ("1–2 cups").
- **No bold/italic**: emphasis is stripped by the parse.

**Known prompt fix (not re-run):** a duration Reference must replace the whole phrase including its article ("a minute or two" → `{rN}`, not "a {rN}").
