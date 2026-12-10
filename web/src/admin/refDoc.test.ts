import { expect, test } from 'vitest'
import { docToText, filterItems, pickerItems, REFERENCE_NODE, textToDoc } from './refDoc'
import { processedDraft } from './testDraft'

// "{rN}" text ↔ the Review editor's document, where a known Reference is a chip.
const known = (id: string) => ['r1', 'r2', 'r3', 'r4', 'r5'].includes(id)
const chip = (id: string) => ({ type: REFERENCE_NODE, attrs: { id } })
const text = (t: string) => ({ type: 'text', text: t })
const roundTrip = (t: string) => docToText(textToDoc(t, known))

test('a step with links becomes text and chips, and back', () => {
  const step = 'Whisk the {r1} into the {r2} for {r3}.'
  expect(textToDoc(step, known)).toEqual({
    type: 'doc',
    content: [
      {
        type: 'paragraph',
        content: [
          text('Whisk the '),
          chip('r1'),
          text(' into the '),
          chip('r2'),
          text(' for '),
          chip('r3'),
          text('.'),
        ],
      },
    ],
  })
  expect(roundTrip(step)).toBe(step)
})

test('a placeholder with no Reference stays text, exactly as it was', () => {
  expect(textToDoc('Whisk {r99} and {r1}.', known).content![0].content).toEqual([
    text('Whisk {r99} and '),
    chip('r1'),
    text('.'),
  ])
  expect(roundTrip('Whisk {r99} and {r1}.')).toBe('Whisk {r99} and {r1}.')
  // Not a placeholder at all: braces, "{R1}", "{r}", "{ r1 }".
  for (const odd of ['{R1} {r} { r1 } {{r1}}', 'a {r1x} b', '{}']) expect(roundTrip(odd)).toBe(odd)
})

test('chips side by side, and chips at the start and end of the text', () => {
  expect(textToDoc('{r1}{r2}', known).content![0].content).toEqual([chip('r1'), chip('r2')])
  expect(textToDoc('{r4} then {r5}', known).content![0].content).toEqual([
    chip('r4'),
    text(' then '),
    chip('r5'),
  ])
  for (const t of ['{r1}{r2}', '{r1}', '{r4} then {r5}', 'Bake {r3}', '{r1}{r99}{r2}']) {
    expect(roundTrip(t)).toBe(t)
  }
})

test('each line is a paragraph, blank lines included', () => {
  const multi = 'Line one {r1}\n\n{r2} line three\n'
  const doc = textToDoc(multi, known)
  expect(doc.content!.map((p) => p.type)).toEqual(['paragraph', 'paragraph', 'paragraph', 'paragraph'])
  expect(doc.content![1]).toEqual({ type: 'paragraph' })
  expect(roundTrip(multi)).toBe(multi)
})

test('plain text, spaces and all, is unchanged', () => {
  for (const t of ['', ' ', 'No links here.', '  two  spaces  ', 'tab\there', 'Ünïcödé ½ cup – 350°F']) {
    expect(roundTrip(t)).toBe(t)
  }
  expect(textToDoc('', known)).toEqual({ type: 'doc', content: [{ type: 'paragraph' }] })
})

test('the editor’s own nodes read back as text: a chip with no id is dropped, a hard break is a line', () => {
  expect(
    docToText({
      type: 'doc',
      content: [
        {
          type: 'paragraph',
          content: [text('a'), { type: REFERENCE_NODE, attrs: { id: null } }, { type: 'hardBreak' }, text('b')],
        },
      ],
    }),
  ).toBe('a\nb')
})

test('the picker names each Reference in plain words, grouped by kind', () => {
  const copy = processedDraft().working_copy!
  copy.references.r6 = { kind: 'temperature', label: '350°F', target: '', fraction: 0, min: 350, max: 350, convection: 0, unit: '' }
  copy.references.r7 = { kind: 'ingredient', label: 'milk (½ cup)', target: 'i2', fraction: 0.5, min: 0, max: 0, convection: 0, unit: '' }
  expect(pickerItems(copy)).toEqual([
    { id: 'r1', kind: 'ingredient', text: '260 g (2¼ cups) Tapioca flour' },
    { id: 'r2', kind: 'ingredient', text: '1 cup Milk' },
    { id: 'r7', kind: 'ingredient', text: 'milk (½ cup)' },
    { id: 'r4', kind: 'equipment', text: '13x18 half sheet pan' },
    { id: 'r5', kind: 'equipment', text: 'parchment paper' },
    { id: 'r6', kind: 'temperature', text: '350°F' },
    { id: 'r3', kind: 'duration', text: '15–18 minutes' },
  ])
})

test('the picker filters on every word typed, and on the kind', () => {
  const items = pickerItems(processedDraft().working_copy!)
  expect(filterItems(items, '').length).toBe(items.length)
  expect(filterItems(items, 'FLOUR').map((x) => x.id)).toEqual(['r1'])
  expect(filterItems(items, 'sheet pan').map((x) => x.id)).toEqual(['r4'])
  expect(filterItems(items, 'times').map((x) => x.id)).toEqual(['r3'])
  expect(filterItems(items, 'butter')).toEqual([])
})
