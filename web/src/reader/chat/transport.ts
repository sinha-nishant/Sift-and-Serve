import { DefaultChatTransport } from 'ai'
import type { Schemas } from '../../api'
import { errorField, errorText } from '../../api'
import type { Factor, Level } from '../recipe'
import { chatPath, sessionToken } from './chatApi'
import { textOf, type ChatMessage } from './messages'

// `useChat`'s transport for `POST .../chat` (spec-reader-chat §5.2, §5.3): the AI SDK's own
// `DefaultChatTransport` reads the stream; this sends our body instead of the SDK's (the Reader's
// last message as `text`, or as the tapped `option`, with the Level and Scale on screen, the
// Turnstile token on a chat's first message, and an anonymous chat's blob or key), the session's
// token for a signed-in person, and turns a JSON refusal before the stream (§5.5) into a
// `ChatRefusal` the panel shows.

export type ChatAsk = Schemas['ChatAsk']

/** What the next call needs from the page and the panel, read when it is sent. */
export type SendContext = {
  level: Level
  scale: Factor
  /** A Turnstile token, on a chat's first message only. */
  turnstile?: string
  /** An anonymous chat's signed blob, once it has one, else its key. */
  blob?: string
  chatKey?: string
}

/** A refusal before the stream: its status, `detail`, and `code` or `limit_kind` when sent. */
export class ChatRefusal extends Error {
  readonly status: number
  readonly detail: string
  readonly code?: string
  readonly limitKind?: 'chat' | 'day'
  readonly nextFreeInHours?: number

  constructor(status: number, body: unknown) {
    const detail = errorText(body, status)
    super(detail)
    this.name = 'ChatRefusal'
    this.status = status
    this.detail = detail
    const code = errorField(body, 'code')
    if (typeof code === 'string') this.code = code
    const kind = errorField(body, 'limit_kind')
    if (kind === 'chat' || kind === 'day') this.limitKind = kind
    const hours = errorField(body, 'next_free_in_hours')
    if (typeof hours === 'number') this.nextFreeInHours = hours
  }
}

/** The body for the Reader's last message (a resend through Try again sends the same one). */
export function askFor(messages: ChatMessage[], context: SendContext): ChatAsk {
  const last = [...messages].reverse().find((m) => m.role === 'user')
  if (!last) throw new Error('No message to send')
  const words = textOf(last)
  const ask: ChatAsk = last.metadata?.tap
    ? { kind: 'tap', option: words, level: context.level, scale: context.scale }
    : { kind: 'message', text: words, level: context.level, scale: context.scale }
  if (context.turnstile) ask.turnstile = context.turnstile
  if (context.blob) ask.blob = context.blob
  else if (context.chatKey) ask.chat_key = context.chatKey
  return ask
}

// A non-2xx answer is JSON (§5.5): thrown as a ChatRefusal, before the SDK reads any stream.
async function refusingFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const response = await fetch(input, init)
  if (response.ok) return response
  const body: unknown = await response.json().catch(() => undefined)
  throw new ChatRefusal(response.status, body)
}

export function chatTransport(slug: string, context: () => SendContext): DefaultChatTransport<ChatMessage> {
  return new DefaultChatTransport<ChatMessage>({
    api: chatPath(slug),
    fetch: refusingFetch,
    prepareSendMessagesRequest: async ({ messages }) => {
      const token = await sessionToken()
      const headers: Record<string, string> = {}
      if (token) headers.Authorization = token
      return { body: askFor(messages, context()), headers }
    },
  })
}
