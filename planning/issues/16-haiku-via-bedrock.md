# How do we call Haiku 5.5 through Amazon Bedrock?

Type: research
Status: closed (out of scope)
Blocked by:

## Question

The Author switched from Vercel AI Gateway to Amazon Bedrock (2026-12-06). The prototypes rely on features that worked through the Gateway. Find out, for Claude Haiku 5.5 on Bedrock in us-east-1:

- the model id and inference profile (US cross-Region), and the prices for input, output and cache reads and writes;
- which API to use from Python: InvokeModel with the Anthropic Messages body, Converse, or the `anthropic` SDK's Bedrock client;
- whether these work, and how they're spelled:
  - strict structured output (`output_config.format`);
  - `effort`;
  - `thinking: {type: "adaptive", display: "summarized"}` with streamed thinking summaries (the publish progress depends on this);
  - streaming;
  - prompt caching and its minimum length;
- quotas and throttling for a new account, and whether Anthropic models need a one-time access request;
- how a Lightsail instance authenticates: an IAM user's access key (Lightsail has no instance roles; confirm) or a Bedrock API key; the least-privilege policy for each;
- whether any Bedrock option gives Haiku web search. Known so far: Bedrock's built-in Web Search supports only OpenAI GPT and Amazon Ergo models, and Claude's own web search tool isn't available on Bedrock.

Rerun the parse prototype (`prototypes/revision-prompts/`) and the streaming prototype (`prototypes/parse-streaming/`) against Bedrock once access exists, and compare the time and output with the Gateway runs.

**2026-12-06, Author.** Closed: the AI Gateway stays, so Bedrock isn't used.
