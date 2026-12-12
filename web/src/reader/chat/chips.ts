import type { ReaderRecipe } from '../recipe'

// Suggestion chips on a chat's first open (spec-reader-chat §3.3), built from the Recipe with no
// AI call. A chip sends its text as the Reader's message.
//
// - One about the Base pan: the pan of the first other available Scale that bakes in a different
//   pan ("I only have a 9x13 pan." from the brownie's 2×), which the reply can answer with
//   "Switch to 2×" (§9.3).
// - One for each of the first three lines the Author gave a substitution note ("I don't have
//   coconut oil.").

const MAX_NOTES = 3

export function chipsFor(recipe: ReaderRecipe): string[] {
  const chips: string[] = []
  const pan = otherPan(recipe)
  if (pan) chips.push(`I only have a ${pan}.`)
  const noted = recipe.groups.flatMap((group) => group.lines).filter((line) => line.substitution_note.trim())
  for (const line of noted.slice(0, MAX_NOTES)) chips.push(`I don't have ${lowerFirst(line.item.trim())}.`)
  return chips
}

// "9×13 rectangular pan" → "9x13 pan": the size as a Reader types it; a pan with no size as written.
function otherPan(recipe: ReaderRecipe): string | undefined {
  const base = recipe.scales.find((s) => s.factor === 1)?.pan ?? recipe.pan
  const other = recipe.scales.find((s) => s.factor !== 1 && s.available && s.pan && s.pan !== base)?.pan
  if (!other) return undefined
  const size = /(\d+(?:\.\d+)?)\s*[×x]\s*(\d+(?:\.\d+)?)/.exec(other)
  return size ? `${size[1]}x${size[2]} pan` : other.trim()
}

// "Coconut oil" → "coconut oil", but "DIY espresso powder" stays.
function lowerFirst(text: string): string {
  if (/^[A-Z]{2}/.test(text)) return text
  return text.charAt(0).toLowerCase() + text.slice(1)
}
