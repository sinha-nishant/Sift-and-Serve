import type { UIMessage } from 'ai'
import type { Schemas } from '../../api'
import type { Level } from '../recipe'

// A chat's messages as `useChat` holds them (spec-reader-chat §5.3): the AI SDK's `UIMessage`
// with our metadata (the counts, and an anonymous chat's key on its first call) and our data
// parts. Type-only use of `ai` here: the launcher reads these helpers without loading the SDK.

export type ChatCounts = Schemas['ChatCounts']

export type ChatMetadata = Partial<ChatCounts> & {
  /** An anonymous chat's key, on its first call's `start`. */
  chat_key?: string
  /** A Reader message that is a tapped Option (sent as `kind: "tap"`). */
  tap?: boolean
}

export type ChatEditsSummary = {
  lines: { changed: number; added: number; removed: number }
  equipment: { added: number; removed: number }
  levels: Level[]
}

export type ChatDataParts = {
  options: { options: string[]; tapped?: string }
  'switch-scale': { scale: number }
  'chat-edits': ChatEditsSummary
  'edits-failed': Record<string, never>
  'chat-state': { blob: string }
}

export type ChatMessage = UIMessage<ChatMetadata, ChatDataParts>

/** The reply's text, joined. */
export function textOf(message: ChatMessage): string {
  return message.parts.map((part) => (part.type === 'text' ? part.text : '')).join('')
}

export function dataOf<K extends keyof ChatDataParts>(message: ChatMessage, name: K): ChatDataParts[K] | undefined {
  for (const part of message.parts) {
    if (part.type === `data-${name}`) return (part as unknown as { data: ChatDataParts[K] }).data
  }
  return undefined
}

/** The Option a reply's Reader tapped: the restored `tapped`, else the next message's tap. */
export function tappedOption(messages: ChatMessage[], index: number): string | undefined {
  const options = dataOf(messages[index]!, 'options')
  if (!options) return undefined
  if (options.tapped) return options.tapped
  const next = messages[index + 1]
  if (next?.role === 'user' && isTap(messages, index + 1)) return textOf(next)
  return undefined
}

/** Whether a Reader message is a tapped Option: sent as one, or restored after a reply whose
 * `tapped` is its text. */
export function isTap(messages: ChatMessage[], index: number): boolean {
  const message = messages[index]!
  if (message.role !== 'user') return false
  if (message.metadata?.tap) return true
  const before = messages[index - 1]
  const options = before?.role === 'assistant' ? dataOf(before, 'options') : undefined
  return options?.tapped !== undefined && options.tapped === textOf(message)
}

/** The last reply with words, for the peek bar. */
export function lastReply(messages: ChatMessage[]): string {
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i]!
    if (message.role === 'assistant' && textOf(message).trim()) return textOf(message).trim()
  }
  return ''
}

/** The newest counts any reply carried (corrected by `message-metadata` when a call was free). */
export function countsOf(messages: ChatMessage[]): ChatCounts | undefined {
  for (let i = messages.length - 1; i >= 0; i--) {
    const meta = messages[i]!.metadata
    if (meta && meta.chat_limit !== undefined && meta.day_limit !== undefined) {
      return {
        chat_used: meta.chat_used ?? null,
        chat_limit: meta.chat_limit ?? null,
        day_used: meta.day_used ?? null,
        day_limit: meta.day_limit ?? null,
        next_free_in_hours: meta.next_free_in_hours ?? null,
      }
    }
  }
  return undefined
}
