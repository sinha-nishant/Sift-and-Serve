import { describe, expect, it } from 'vitest'
import type { ReaderRecipe } from '../recipe'
import { BROWNIES } from '../testRecipe'
import { chipsFor } from './chips'

// Suggestion chips (spec-reader-chat §3.3): built from the Recipe with no AI call, one about its
// Base pan (from a Scale that bakes in another pan) and one for each of up to three lines the
// Author gave a substitution note.

function withNotes(notes: Record<string, string>): ReaderRecipe {
  return {
    ...BROWNIES,
    groups: BROWNIES.groups.map((group) => ({
      ...group,
      lines: group.lines.map((line) => ({ ...line, substitution_note: notes[line.item] ?? '' })),
    })),
  }
}

describe('chipsFor', () => {
  it("gives the brownie's Base pan chip from its 2× Scale's pan", () => {
    expect(chipsFor(BROWNIES)).toEqual(['I only have a 9x13 pan.'])
  })

  it('adds a chip for each line with a substitution note, after the pan', () => {
    const recipe = withNotes({ 'Coconut oil': 'Butter works too.', 'Dark chocolate': 'Any 70% bar.' })
    expect(chipsFor(recipe)).toEqual([
      'I only have a 9x13 pan.',
      "I don't have dark chocolate.",
      "I don't have coconut oil.",
    ])
  })

  it('takes at most three substitution notes', () => {
    const lines = ['Flour', 'Sugar', 'Eggs', 'Cocoa'].map((item) => ({
      ...BROWNIES.groups[0]!.lines[0]!,
      item,
      substitution_note: 'Something else.',
    }))
    const recipe = { ...BROWNIES, groups: [{ name: '', lines }] }
    expect(chipsFor(recipe)).toEqual([
      'I only have a 9x13 pan.',
      "I don't have flour.",
      "I don't have sugar.",
      "I don't have eggs.",
    ])
  })

  it('gives no pan chip when no other Scale bakes in another pan', () => {
    const recipe = { ...BROWNIES, scales: BROWNIES.scales.filter((s) => s.factor === 1) }
    expect(chipsFor(recipe)).toEqual([])
  })

  it('skips an unavailable Scale and keeps a pan with no size as it is written', () => {
    const recipe: ReaderRecipe = {
      ...BROWNIES,
      scales: [
        { ...BROWNIES.scales[1]! },
        { ...BROWNIES.scales[2]!, available: false },
        { ...BROWNIES.scales[0]!, available: true, pan: 'loaf pan' },
      ],
    }
    expect(chipsFor(recipe)).toEqual(['I only have a loaf pan.'])
  })

  it('keeps an acronym or a name as written', () => {
    const recipe = withNotes({ 'Dark chocolate': 'x' })
    recipe.groups[0]!.lines[0]!.item = 'DIY espresso powder'
    expect(chipsFor(recipe)).toContain("I don't have DIY espresso powder.")
  })
})
