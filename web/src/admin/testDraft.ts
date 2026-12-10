import type { Draft, Issue, IssueAction, IssueTarget } from './drafts'

// One Issues panel item, as the view sends it.
export const issue = (text: string, target: IssueTarget, actions: IssueAction[] = [], name = ''): Issue => ({
  text,
  target,
  actions,
  name,
})

// A processed draft as `GET /admin/recipes/<id>` returns it, for the page's tests: Pão de
// Queijo, cut down.
export const stage = (
  state: string,
  progress = '',
  error: string | null = null,
  error_link: { label: string; url: string } | null = null,
) =>
  ({
    state,
    progress,
    error,
    error_link,
    can_retry: state === 'failed',
    started_at: state === 'waiting' ? null : '2026-12-07T03:40:00+00:00',
    elapsed_seconds: 12,
    estimate_seconds: 60,
  }) as Draft['processing']

export const recipe: Draft['recipe'] = {
  id: 7,
  title: 'New recipe',
  slug: 'new-recipe-1a2b',
  state: 'draft',
  slug_editable: true,
  first_published_at: null,
  pending_changes: false,
}

// What a draft without Revisions, scales or Admin changes sends besides its Working copy.
export const NOTHING_ELSE = {
  admin_changed: false,
  locked: false,
  beginner: null,
  expert: null,
  revisions: null,
  revision_notes: { beginner: [], expert: [] },
  scales: null,
  publish_changes: null,
} satisfies Partial<Draft>

export function processedDraft(version = 'v1'): Draft {
  return {
    ...NOTHING_ELSE,
    recipe: { ...recipe, title: 'Pão de Queijo', slug: 'pao-de-queijo' },
    version,
    processing: stage('done', 'Ingredients: 11 · Links: 18 · Steps: 8'),
    weight_lookups: stage('done', 'Added 1 looked-up amount'),
    working_copy: {
      title: 'Pão de Queijo',
      headnote: '',
      yield: '',
      yield_value: null,
      category: { name: 'Breads', is_new: true },
      times: { active: { minutes: 20, text: '20 minutes' }, total: { minutes: 40, text: '40 minutes' } },
      equipment: [
        {
          id: 'e1',
          name: 'half sheet pan',
          size: '13x18',
          type: 'shaped_pan',
          new: false,
          is_base_pan: true,
          proposed: false,
          linked_from: ['Hobbyist step 2'],
        },
        {
          id: 'e2',
          name: 'parchment paper',
          size: '',
          type: 'other',
          new: false,
          is_base_pan: false,
          proposed: false,
          linked_from: ['Hobbyist step 2', 'Beginner step 3'],
        },
        {
          id: 'e3',
          name: 'sieve',
          size: '',
          type: 'other',
          new: false,
          is_base_pan: false,
          proposed: false,
          linked_from: [],
        },
      ],
      no_pan: false,
      groups: [
        {
          id: 'g1',
          name: '',
          lines: [
            {
              id: 'i1',
              item: 'Tapioca flour',
              item_plural: 'Tapioca flour',
              brand: '',
              amount: '260 g (2¼ cups)',
              prep_note: '',
              substitution_note: '',
              optional: false,
              no_measure_phrase: '',
              primary: 'weight',
              measures: [
                {
                  kind: 'weight',
                  min: 260,
                  max: 260,
                  unit: 'g',
                  unit_plural: 'g',
                  text: '260 g',
                  source: null,
                  note: null,
                },
                {
                  kind: 'volume',
                  min: 2.25,
                  max: 2.25,
                  unit: 'cup',
                  unit_plural: 'cups',
                  text: '2¼ cups',
                  source: 'https://example.com/king-arthur',
                  note: 'King Arthur weight chart',
                },
              ],
              looked_up: [
                { text: '2¼ cups', source: 'https://example.com/king-arthur', note: 'King Arthur weight chart' },
              ],
            },
            {
              id: 'i2',
              item: 'Milk',
              item_plural: 'Milk',
              brand: '',
              amount: '1 cup',
              prep_note: '',
              substitution_note: '',
              optional: false,
              no_measure_phrase: '',
              primary: 'volume',
              measures: [
                {
                  kind: 'volume',
                  min: 1,
                  max: 1,
                  unit: 'cup',
                  unit_plural: 'cups',
                  text: '1 cup',
                  source: null,
                  note: null,
                },
              ],
              looked_up: [],
            },
          ],
        },
      ],
      method: [
        { number: 1, text: 'Whisk the {r1} into the {r2}.', substeps: [] },
        { number: 2, text: 'Bake on the {r4} lined with {r5} for {r3}, until lightly golden.', substeps: [] },
      ],
      references: {
        r1: { kind: 'ingredient', label: 'tapioca flour', target: 'i1', fraction: 1, min: 0, max: 0, convection: 0, unit: '' },
        r2: { kind: 'ingredient', label: 'milk', target: 'i2', fraction: 1, min: 0, max: 0, convection: 0, unit: '' },
        r3: { kind: 'duration', label: '15–18 minutes', target: '', fraction: 0, min: 15, max: 18, convection: 0, unit: '' },
        r4: { kind: 'equipment', label: 'half sheet pan', target: 'e1', fraction: 0, min: 0, max: 0, convection: 0, unit: '' },
        r5: { kind: 'equipment', label: 'parchment paper', target: 'e2', fraction: 0, min: 0, max: 0, convection: 0, unit: '' },
      },
      issues: {
        must_fix: [issue('Missing yield', { field: 'yield' })],
        check: [issue('New Category proposed: Breads', { field: 'category' })],
        fyi: [],
      },
    },
    lists: {
      categories: [
        { id: 1, name: 'Cakes' },
        { id: 2, name: 'Cookies' },
      ],
      equipment: [
        { id: 3, name: 'half sheet pan', type: 'shaped_pan', sizes: ['13x18'] },
        { id: 4, name: 'square pan', type: 'shaped_pan', sizes: ['8x8', '9x9'] },
        { id: 15, name: 'sieve', type: 'other', sizes: [] },
        { id: 16, name: 'cooling rack', type: 'other', sizes: [] },
        { id: 17, name: 'parchment paper', type: 'other', sizes: [] },
      ],
    },
  }
}
