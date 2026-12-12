import type { ReactNode } from 'react'
import type { ChatMark, ChatPart } from '../recipe'

// Recipe chat's sage ink on the Recipe page (spec-reader-chat §3.5; the canvas's sage marks,
// variant A): changed or added words in sage, removed lines and Equipment dimmed and struck. The
// page only styles what the API marked (§8). Every mark carries `data-chat-mark`, so the panel's
// "Show me" can scroll to the first one; screen readers hear "changed: … end of change",
// "removed: …", and "Added:", "Changed:" or "Removed:" before a line or tile.

/** A run the chat changed: sage, medium weight, no underline; inside bold text it stays bold. */
export function Changed({ children, bold = false }: { children: ReactNode; bold?: boolean }) {
  return (
    <ins data-chat-mark="" className={`text-sage no-underline ${bold ? 'font-semibold' : 'font-medium'}`}>
      <span className="sr-only">changed: </span>
      {children}
      <span className="sr-only"> end of change</span>
    </ins>
  )
}

/** A Reference to a line or Equipment item the chat dropped, with its Original label. */
export function Removed({ children }: { children: ReactNode }) {
  return (
    <del data-chat-mark="" className="line-through decoration-1 opacity-55">
      <span className="sr-only">removed: </span>
      {children}
    </del>
  )
}

/** A changed line's field as the API's Parts: its `changed` runs in sage. */
export function Runs({ parts, bold = false }: { parts: ChatPart[]; bold?: boolean }) {
  return parts.map((part, i) =>
    part.changed ? (
      <Changed key={i} bold={bold}>
        {part.text}
      </Changed>
    ) : (
      <span key={i}>{part.text}</span>
    ),
  )
}

const SR_PREFIX: Record<ChatMark, string> = { added: 'Added: ', changed: 'Changed: ', removed: 'Removed: ' }

/** The hidden "Added:", "Changed:" or "Removed:" before a line, tile or chip. */
export function SrMark({ mark }: { mark: ChatMark | null | undefined }) {
  if (!mark) return null
  return <span className="sr-only">{SR_PREFIX[mark]}</span>
}
