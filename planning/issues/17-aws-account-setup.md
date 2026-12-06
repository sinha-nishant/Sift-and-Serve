# Set up AWS for the recipes app

Type: task
Status: closed (out of scope)
Blocked by: 16

## Question

The Author does these steps in the AWS console; they involve credentials, so the agent doesn't.

1. In us-east-1, request access to Anthropic models in Bedrock, if the research ticket confirms it's needed.
2. Create an IAM user (or Bedrock API key) with only the permissions the research ticket lists: Bedrock invoke for Haiku 5.5's profile, plus the Lightsail bucket.
3. Store the credential in the local `.env`, never in chat.
4. Enable Lightsail VPC peering only if something needs it. Supabase doesn't.

Then the agent runs a read-only check with the AWS MCP server and a one-call Haiku smoke test, printing no secrets. Record what was created (names only) in the Answer.

**2026-12-06, Author.** Closed: the AI Gateway stays, so Bedrock isn't used.
