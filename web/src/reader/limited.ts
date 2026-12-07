// The Reader API's rate limit (api/src/recipes_api/rate_limit.py): past 60 requests a minute
// it answers 429 with a plain message. The pages show that message, not a generic failure.

const FALLBACK = 'Too many requests. Wait a minute and try again.'

export class RateLimited extends Error {
  name = 'RateLimited'
}

// The error for a response that isn't ok: the server's message for a 429, else its status.
export async function responseError(response: Response): Promise<Error> {
  if (response.status !== 429) return new Error(`HTTP ${response.status}`)
  let detail = ''
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') detail = body.detail.trim()
  } catch {
    // Not the API's JSON (a proxy's page, say): fall back to the usual words.
  }
  return new RateLimited(detail || FALLBACK)
}

// What a page shows for a 429, or undefined for any other failure.
export function limitedMessage(error: unknown): string | undefined {
  return error instanceof RateLimited ? `${error.message} The limit is temporary.` : undefined
}
