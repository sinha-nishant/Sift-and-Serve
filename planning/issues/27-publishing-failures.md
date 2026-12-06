# What happens when a publishing stage fails?

Type: grilling
Status: resolved
Blocked by: 

## Question

Decide, for each stage (parse, weight lookups, Beginner, Expert, checks, scales):

- Retries: how many, with what wait, and which errors are worth retrying (timeouts, 429, 5xx, a schema-validation failure).
- AI Gateway and provider outages: rely on the Gateway's failover, and what the Author sees if every provider fails.
- A partial fan-out: one Revision done, the other failed. Keep the success and rerun only the failure.
- A server restart mid-publish: the draft shows which stages lack results, and reopening reruns them (decided). Confirm how a stuck "running" stage is detected (a timestamp and timeout).
- Gateway data-retention settings (zero data retention is free with purchased credits).

## Comments

**2026-12-06, round 1 (Author).** F1, F2, F4, F5 and F6 agreed as recommended:
- **F1:** timeouts, 429 and 5xx are retried twice (about 2 s, then 8 s, or the `retry-after` value). A schema-validation failure is retried once.
- **F2:** if every provider fails, the stage shows "Couldn't reach the AI service" with Retry, and the Draft keeps the finished work.
- **F4:** a running stage with no Draft update for 60 s is marked failed and offers Retry.
- **F5:** zero data retention is on in the AI Gateway.
- **F6:** the Admin recipe list shows each Draft's state.

F3, partial fan-out: the Author asked how it happens. Explanation sent; awaiting confirmation.

**2026-12-06, Author.** F3 agreed.

## Answer

- **Retries:**
  - Timeouts, 429 and 5xx: retried twice, after about 2 s and then 8 s, or after `retry-after` when the response gives one.
  - Output that fails schema validation: retried once.
  - Revision checks: auto-retried once (decided earlier), then shown to the Author.
- **Outages:** the AI Gateway's provider failover is relied on. If every attempt still fails, the stage shows "Couldn't reach the AI service" with Retry. The Draft keeps all finished work.
- **Partial fan-out:** Beginner and Expert are independent calls. One can fail through a transient error, bad output, failed checks or a truncated reply while the other succeeds. The success is kept, and only the failed level gets "Retry Beginner" or "Retry Expert".
- **Stuck stages:** a running stage updates the Draft every 5 s. With no update for 60 s, the stage is marked failed and offers Retry. This also covers a server restart or deploy mid-publish.
- **Data retention:** zero data retention is on in the AI Gateway (free with purchased credits).
- **Leaving the page:** the Admin recipe list shows each Draft's state: "Reading…", "Ready to check", "Ready to publish" or "Needs attention". There are no emails.
