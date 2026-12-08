import type { JSONContent } from '@tiptap/core'
import type { Reference, WorkingCopy } from './drafts'

// Step text, prep notes and Substitution notes hold References as "{rN}" placeholders. The
// Review editor shows each one as a chip instead: these turn the saved text into the editor's
// document and back, and name each Reference in plain words for the "@" picker.
//
// Kept free of the editor itself (type imports only), so it costs Review nothing to import.

// The editor's node for a chip. Its `id` is the placeholder's name ("r4").
export const REFERENCE_NODE = 'reference'

// A line of text: plain text and chips. A placeholder whose Reference isn't known stays text,
// so it is saved exactly as it was.
function lineContent(line: string, isKnown: (id: string) => boolean): JSONContent[] {
  const content: JSONContent[] = []
  let last = 0
  for (const match of line.matchAll(/\{(r\d+)\}/g)) {
    if (!isKnown(match[1])) continue
    if (match.index > last) content.push({ type: 'text', text: line.slice(last, match.index) })
    content.push({ type: REFERENCE_NODE, attrs: { id: match[1] } })
    last = match.index + match[0].length
  }
  if (last < line.length) content.push({ type: 'text', text: line.slice(last) })
  return content
}

// "{rN}" text → the editor's document: one paragraph per line.
export function textToDoc(text: string, isKnown: (id: string) => boolean): JSONContent {
  return {
    type: 'doc',
    content: text.split('\n').map((line) => {
      const content = lineContent(line, isKnown)
      return content.length > 0 ? { type: 'paragraph', content } : { type: 'paragraph' }
    }),
  }
}

function inlineText(node: JSONContent): string {
  if (node.type === 'text') return node.text ?? ''
  if (node.type === REFERENCE_NODE) {
    const id = node.attrs?.id as unknown
    return typeof id === 'string' && id ? `{${id}}` : ''
  }
  if (node.type === 'hardBreak') return '\n'
  return (node.content ?? []).map(inlineText).join('')
}

// The editor's document → the "{rN}" text the API takes: lines joined by "\n".
export function docToText(doc: JSONContent): string {
  return (doc.content ?? []).map(inlineText).join('\n')
}

// ---------- The "@" picker ----------

export type PickerItem = { id: string; kind: string; text: string }

// The picker's groups, in order, with their headings.
export const KIND_HEADINGS: [string, string][] = [
  ['ingredient', 'Ingredients'],
  ['group', 'Ingredient groups'],
  ['equipment', 'Equipment'],
  ['temperature', 'Temperatures'],
  ['duration', 'Times'],
  ['scaled_amount', 'Amounts that scale'],
  ['fixed_amount', 'Amounts that never scale'],
  ['size', 'Sizes'],
]

export function kindHeading(kind: string): string {
  return KIND_HEADINGS.find(([k]) => k === kind)?.[1] ?? kind.replace('_', ' ')
}

type CopyParts = Pick<WorkingCopy, 'references' | 'groups' | 'equipment'>

// A Reference in plain words: "260 g (2¼ cups) Tapioca flour", "9x13 pan", "350°F".
export function describeReference(ref: Reference, copy: CopyParts): string {
  if (ref.kind === 'ingredient') {
    const line = copy.groups.flatMap((g) => g.lines).find((l) => l.id === ref.target)
    const whole = ref.fraction === undefined || Math.abs(ref.fraction - 1) < 1e-6
    // A share of a line: its label already says how much ("tapioca flour (130 g)").
    if (!line || !whole) return ref.label
    const amount = line.amount || line.no_measure_phrase
    return amount ? `${amount} ${line.item}` : line.item
  }
  if (ref.kind === 'group') {
    const group = copy.groups.find((g) => g.id === ref.target)
    return group?.name || ref.label
  }
  if (ref.kind === 'equipment') {
    const item = copy.equipment.find((e) => e.id === ref.target)
    if (!item) return ref.label
    return item.size ? `${item.size} ${item.name}` : item.name
  }
  return ref.label
}

const refNumber = (id: string) => Number(id.slice(1))

// Every Reference of the Recipe, grouped by kind in the picker's order, then by number.
export function pickerItems(copy: CopyParts): PickerItem[] {
  const order = (kind: string) => {
    const n = KIND_HEADINGS.findIndex(([k]) => k === kind)
    return n === -1 ? KIND_HEADINGS.length : n
  }
  return Object.entries(copy.references)
    .map(([id, ref]) => ({ id, kind: ref.kind, text: describeReference(ref, copy) }))
    .sort((a, b) => order(a.kind) - order(b.kind) || refNumber(a.id) - refNumber(b.id))
}

// The items matching what the Author typed after "@": every word, anywhere in the item's words
// or its kind ("flour", "350", "pan", "time").
export function filterItems(items: PickerItem[], query: string): PickerItem[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  if (words.length === 0) return items
  return items.filter((item) => {
    const haystack = `${item.text} ${kindHeading(item.kind)}`.toLowerCase()
    return words.every((w) => haystack.includes(w))
  })
}
