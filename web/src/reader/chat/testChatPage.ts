import type { ChatRecipe } from '../recipe'
import { BROWNIES } from '../testRecipe'

// The brownie's chat page "With my changes", hand-written in the shape `chat_page.py` sends (spec-
// reader-chat §5.2), for tests: a changed line (more chocolate), a removed line (the coconut
// oil), an added line (butter), the sieve swapped for a whisk, a Step word changed, a Reference
// to the dropped sieve, and a changed bake time.

const VERSION = { number: 1, published_at: '2026-12-01T10:00:00+00:00' }

export const CHAT_BROWNIES: ChatRecipe = {
  ...BROWNIES,
  equipment: ['8×8 square pan', 'parchment paper', 'sieve', 'whisk'],
  equipment_chat: [null, null, 'removed', 'added'],
  groups: [
    {
      name: 'Ganache',
      lines: [
        {
          amount: '150 g',
          item: 'Dark chocolate',
          brand: 'Guittard',
          prep_note: 'chopped',
          substitution_note: '',
          optional: false,
          looked_up: false,
          chat: 'changed',
          marks: {
            amount: [{ text: '150 g', changed: true }],
            item: [{ text: 'Dark chocolate' }],
            prep_note: [{ text: 'chopped' }],
          },
        },
        {
          amount: '½ cup (100 g)',
          item: 'Coconut oil',
          brand: '',
          prep_note: '',
          substitution_note: '',
          optional: false,
          looked_up: false,
          chat: 'removed',
          marks: null,
        },
        {
          amount: '113 g',
          item: 'Butter',
          brand: '',
          prep_note: 'melted',
          substitution_note: '',
          optional: false,
          looked_up: false,
          chat: 'added',
          marks: null,
        },
      ],
    },
    {
      name: '',
      lines: [
        {
          amount: '',
          item: 'Salt, to taste',
          brand: '',
          prep_note: '',
          substitution_note: '',
          optional: false,
          looked_up: false,
          chat: null,
          marks: null,
        },
      ],
    },
  ],
  // No Sources: the changed lines carry none, and the coconut oil is gone.
  sources: [],
  method: [
    {
      number: 1,
      of: 2,
      parts: [
        { text: 'Whisk', changed: true },
        { text: ' the ' },
        { text: 'chocolate', kind: 'ingredient' },
        { text: ' through the ' },
        { text: 'sieve', kind: 'equipment', removed: true },
        { text: '.' },
      ],
      substeps: [
        { number: '1.1', parts: [{ text: 'Stir in the ' }, { text: 'espresso mixture', kind: 'group' }, { text: '.' }] },
      ],
      needs: [
        { amount: '150 g', item: 'dark chocolate', chat: 'changed' },
        { amount: '113 g', item: 'butter', chat: 'added' },
      ],
    },
    {
      number: 2,
      of: 2,
      parts: [
        { text: 'Bake at ' },
        { text: '325°F (165°C)', kind: 'temperature', changed: true },
        { text: ' for ' },
        { text: '30 minutes', kind: 'duration', timer: { min: 30, max: 30 }, changed: true },
        { text: '.' },
      ],
      substeps: [],
      needs: [],
    },
  ],
  version: VERSION,
  live_version: VERSION,
  has_edits: true,
  level_states: { hobbyist: 'own_edits', beginner: 'none', expert: 'none' },
}

/** The same chat's Original: the Version's page, no marks. */
export const CHAT_ORIGINAL: ChatRecipe = {
  ...BROWNIES,
  groups: BROWNIES.groups.map((group) => ({
    ...group,
    lines: group.lines.map((line) => ({ ...line, chat: null, marks: null })),
  })),
  method: BROWNIES.method.map((step) => ({ ...step, needs: step.needs.map((need) => ({ ...need, chat: null })) })),
  equipment_chat: BROWNIES.equipment.map(() => null),
  version: VERSION,
  live_version: VERSION,
  has_edits: true,
  level_states: CHAT_BROWNIES.level_states,
}
