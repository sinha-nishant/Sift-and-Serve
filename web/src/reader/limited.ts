import { errorField } from '../api'

// The Reader API's rate limit (api/src/recipes_api/rate_limit.py): past 60 requests a minute
// it answers 429 with a plain message. The pages show that message, not a generic failure.

const FALLBACK = 'Too many requests. Wait a minute and try again.'

export class RateLimited extends Error {
  name = 'RateLimited'
}

// The error for a reply that isn't ok: the server's message for a 429, else its status. The
// body may not be the API's JSON (a proxy's page, say): then the usual words.
export function responseError(status: number, body: unknown): Error {
  if (status !== 429) return new Error(`HTTP ${status}`)
  const detail = errorField(body, 'detail')
  return new RateLimited((typeof detail === 'string' && detail.trim()) || FALLBACK)
}

// What a page shows for a 429, or undefined for any other failure.
export function limitedMessage(error: unknown): string | undefined {
  return error instanceof RateLimited ? `${error.message} The limit is temporary.` : undefined
}
