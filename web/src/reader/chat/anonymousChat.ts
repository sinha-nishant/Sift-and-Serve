import type { Level } from '../recipe'
import type { ChatMessage } from './messages'

// An anonymous Reader's chat lives in this browser tab only (spec-reader-chat §1, §3.9, §5.4):
// `sessionStorage`, by Recipe slug, holds the signed blob the server sent on the last completed
// turn (opaque here: it is posted back as it came), the chat key while there is no blob yet, the
// messages for the panel, and the Levels the page's return-visit flip opens at. A reload in the
// same tab restores it; closing the tab ends it; Start over drops it.

export type AnonymousChat = {
  blob?: string
  chatKey?: string
  messages: ChatMessage[]
  /** The Level of the chat's first turn. */
  firstLevel?: Level
  /** The Level of the last turn whose reply carried `data-chat-edits`. */
  editLevel?: Level
}

const PREFIX = 'recipes.chat.'

function storage(): Storage | undefined {
  try {
    return globalThis.sessionStorage
  } catch {
    return undefined // blocked: the chat just isn't kept across a reload
  }
}

export function loadAnonymous(slug: string): AnonymousChat | undefined {
  try {
    const raw = storage()?.getItem(PREFIX + slug)
    if (!raw) return undefined
    const kept = JSON.parse(raw) as Partial<AnonymousChat> | null
    if (!kept || !Array.isArray(kept.messages)) return undefined
    return {
      blob: typeof kept.blob === 'string' ? kept.blob : undefined,
      chatKey: typeof kept.chatKey === 'string' ? kept.chatKey : undefined,
      messages: kept.messages,
      firstLevel: kept.firstLevel,
      editLevel: kept.editLevel,
    }
  } catch {
    return undefined
  }
}

export function saveAnonymous(slug: string, chat: AnonymousChat): void {
  try {
    storage()?.setItem(PREFIX + slug, JSON.stringify(chat))
  } catch {
    // Full or blocked: kept in memory only.
  }
}

export function clearAnonymous(slug: string): void {
  try {
    storage()?.removeItem(PREFIX + slug)
  } catch {
    // Nothing kept.
  }
}

/** Whether this tab holds a chat on the Recipe (the corner button's dot, the peek bar's last reply). */
export function hasAnonymousChat(slug: string): boolean {
  return (loadAnonymous(slug)?.messages.length ?? 0) > 0
}

/** The Level the page opens "With my changes" at (§3.9): the last turn with edits', else the
 * first turn's. */
export function chatLevel(chat: AnonymousChat | undefined): Level | undefined {
  return chat?.editLevel ?? chat?.firstLevel
}
