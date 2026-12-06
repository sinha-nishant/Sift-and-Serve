# How do we call Haiku through OpenRouter?

Type: research
Status: resolved
Blocked by: 

## Question

OpenRouter facts for calling Claude Haiku: current Haiku model ids and per-token pricing (incl. OpenRouter's fee), structured output / JSON schema / tool-calling support for Haiku via OpenRouter, the recommended Python client (OpenAI-compatible SDK?), rate limits, how credits/payment work, provider routing (Anthropic vs Bedrock/Vertex) and whether prompt caching is supported. Enough to judge a parse call + two Revision calls per publish.

## Answer

- **Model:** pin `anthropic/claude-haiku-5.5`. This is Claude Haiku 5.5, Anthropic's current Haiku (released 2026-10-07), with 1M context and 128k max output. Adaptive thinking is on by default. Don't send `temperature`, `top_p` or `top_k`.
- **Pricing:** $0.10 per million input tokens and $0.50 per million output tokens, for prompts up to 100k tokens. That is Anthropic's list price. OpenRouter adds no token markup; its fee is 5.5% on card credit purchases (minimum $0.80), or 5% in crypto. Credits are prepaid and may expire after 1 year. Thinking tokens are billed as output.
- **Structured output:** supported. Send `response_format` with type `json_schema` and `strict: true`, plus `provider.require_parameters: true`. The flag matters because Bedrock and Claude Platform on AWS don't list `structured_outputs`; Anthropic, Vertex and Azure do. Still validate responses with Pydantic. Tool calling works on all five providers as a fallback.
- **Python client:** the `openai` SDK with `base_url="https://openrouter.ai/api/v1"`, passing `provider` and `reasoning` via `extra_body`. OpenRouter's own `openrouter` package is an alternative.
- **Rate limits:** paid models have no platform request cap. The only limit is an "in-flight budget" tied to credit balance, which shows up as a 402 with `Retry-After`. A per-key spend limit is available.
- **Routing:** by default OpenRouter load-balances across Anthropic, Vertex, Azure, Bedrock and Claude Platform on AWS, all at the same price, with automatic fallback. Prompt caching is supported (512-token minimum) but isn't worth it for v1.
- **Cost per publish** (1 parse call + 2 Revision calls): about 9k input and 8k output tokens at `low` effort, so roughly **$0.006 including the card fee**. Even pessimistically it is about 2¢, so $10 of credit covers over a thousand publishes.

[findings](../research/openrouter-haiku.md)
