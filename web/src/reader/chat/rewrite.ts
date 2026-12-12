import type { Factor, Level } from '../recipe'
import { loadAnonymous, saveAnonymous } from './anonymousChat'
import { chatPath, sessionFetch } from './chatApi'
import type { ChatCounts } from './messages'
import { ChatRefusal, type ChatAsk } from './transport'

// The Level rewrite's call (spec-reader-chat §3.7, §5.2, §5.3, §6.8): `POST .../chat` with
// `kind: "rewrite"`, outside `useChat` (a rewrite isn't in the chat log). Its stream is short and
// has no words: `start` with the counts, then `data-chat-edits` (it passed) or `data-edits-failed`
// (it failed twice, and was free: `message-metadata` has the corrected counts), an anonymous
// chat's `data-chat-state` (its new blob, kept in the tab here), and `finish`; or an `error` part.

export type RewriteOutcome =
  | { kind: 'done'; counts?: ChatCounts }
  | { kind: 'failed'; counts?: ChatCounts }
  /** A limit was reached (429 with `limit_kind`): no messages left. */
  | { kind: 'limit' }

type Part = {
  type: string
  data?: { blob?: string }
  messageMetadata?: Partial<ChatCounts>
}

function countsIn(metadata: Partial<ChatCounts> | undefined): ChatCounts | undefined {
  if (!metadata || metadata.chat_used === undefined) return undefined
  return {
    chat_used: metadata.chat_used,
    chat_limit: metadata.chat_limit ?? null,
    day_used: metadata.day_used ?? null,
    day_limit: metadata.day_limit ?? null,
    next_free_in_hours: metadata.next_free_in_hours ?? null,
  }
}

/** The stream's JSON parts; SSE comments (`: ping`) and `[DONE]` skipped. */
export function streamParts(text: string): Part[] {
  return text
    .split('\n')
    .filter((line) => line.startsWith('data: '))
    .map((line) => line.slice('data: '.length))
    .filter((data) => data !== '[DONE]')
    .map((data) => JSON.parse(data) as Part)
}

/** Rewrite `target`'s Steps. A signed-in chat is the session's; an anonymous one sends this
 * tab's blob and keeps the new one. */
export async function rewriteLevel(
  slug: string,
  target: Level,
  scale: Factor,
  signedIn: boolean,
): Promise<RewriteOutcome> {
  const kept = signedIn ? undefined : loadAnonymous(slug)
  const body: ChatAsk = { kind: 'rewrite', target_level: target, level: target, scale }
  if (kept?.blob) body.blob = kept.blob
  else if (kept?.chatKey) body.chat_key = kept.chatKey
  let response: Response
  try {
    response = await sessionFetch(chatPath(slug), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  } catch {
    return { kind: 'failed' }
  }
  if (!response.ok) {
    const refusal = new ChatRefusal(response.status, await response.json().catch(() => undefined))
    return refusal.limitKind ? { kind: 'limit' } : { kind: 'failed' }
  }
  let parts: Part[]
  try {
    parts = streamParts(await response.text())
  } catch {
    return { kind: 'failed' }
  }
  let counts: ChatCounts | undefined
  let passed = false
  for (const part of parts) {
    if (part.type === 'start' || part.type === 'message-metadata') counts = countsIn(part.messageMetadata) ?? counts
    if (part.type === 'data-chat-edits') passed = true
    if (part.type === 'data-chat-state' && part.data?.blob && !signedIn) {
      const now = loadAnonymous(slug) ?? { messages: [] }
      saveAnonymous(slug, { ...now, blob: part.data.blob })
    }
  }
  const finished = parts.some((part) => part.type === 'finish')
  return passed && finished ? { kind: 'done', counts } : { kind: 'failed', counts }
}
