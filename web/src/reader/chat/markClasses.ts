import type { ChatMark } from '../recipe'

// The classes of Recipe chat's marks on the Recipe page (spec-reader-chat §3.5; the canvas's
// sage marks, variant A). The mark elements themselves are in marks.tsx.

/** An Ingredient line's words: an added line wholly sage, a removed one struck at 55%. */
export function lineClass(mark: ChatMark | null | undefined): string {
  if (mark === 'added') return 'font-medium text-sage'
  if (mark === 'removed') return 'line-through decoration-1 opacity-55'
  return ''
}

/** An Equipment tile: removed neutral, greyscale and faint; added on sage. */
export function tileClass(mark: ChatMark | null | undefined): string {
  if (mark === 'removed') return 'opacity-45 grayscale'
  return ''
}

export function tileBoxClass(mark: ChatMark | null | undefined): string {
  if (mark === 'removed') return 'border-line bg-seg'
  if (mark) return 'border-sage-line bg-sage-soft'
  return 'border-tile-line bg-tile'
}

export function tileLabelClass(mark: ChatMark | null | undefined): string {
  if (mark === 'removed') return 'text-muted line-through decoration-1'
  if (mark) return 'font-semibold text-sage'
  return ''
}

/** A "You'll need" chip: added or changed in the added tile's look; removed struck. */
export function chipClass(mark: ChatMark | null | undefined): string {
  if (mark === 'removed') return 'border-tile-line bg-tile line-through decoration-1 opacity-55'
  if (mark) return 'border-sage-line bg-sage-soft'
  return 'border-tile-line bg-tile'
}

/** The attribute every mark carries, or none. */
export function markAttribute(mark: ChatMark | null | undefined): { 'data-chat-mark'?: string } {
  return mark ? { 'data-chat-mark': '' } : {}
}
