// Sample data for the design-sync previews (.design-sync/previews/*.tsx). Built on the web
// tests' own fixtures, so the previews keep the API's real shapes: a change there that breaks a
// sample fails the typecheck in .design-sync/build.sh instead of drifting silently.

import type { Category } from '../web/src/admin/categories'
import type { Draft, Revision, Scale, Scales } from '../web/src/admin/drafts'
import type { Milestone, MilestoneList } from '../web/src/admin/milestones'
import type { Photo } from '../web/src/admin/photos'
import type { ListedRecipe, RecipeList } from '../web/src/admin/recipeStates'
import { processedDraft, stage } from '../web/src/admin/testDraft'
import type { RecipeCard } from '../web/src/reader/home'
import { BROWNIES } from '../web/src/reader/testRecipe'

export { BROWNIES }

// A food-photo stand-in: no network in a preview, so an inline SVG in the site's colours.
export const PHOTO_URL =
  'data:image/svg+xml;utf8,' +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400" viewBox="0 0 600 400">' +
      '<rect width="600" height="400" fill="#e9dcc7"/>' +
      '<circle cx="300" cy="210" r="130" fill="#c99a5b"/>' +
      '<circle cx="300" cy="210" r="96" fill="#e2b877"/>' +
      '<circle cx="262" cy="182" r="14" fill="#f6e3b8"/><circle cx="336" cy="236" r="10" fill="#f6e3b8"/>' +
      '</svg>',
  )
export const PHOTO: Photo = { large: PHOTO_URL, small: PHOTO_URL }

export const CARDS: RecipeCard[] = [
  { slug: 'pao-de-queijo', title: 'Pão de Queijo', photo: PHOTO_URL, makes: '30 pieces', time: 'About 4 hr (1 hr 15 min active)', category: 'Breads' },
  { slug: 'brownies', title: 'Fudgy Brownies', photo: PHOTO_URL, makes: '16 brownies', time: 'About 1 hr', category: 'Bars & brownies' },
  { slug: 'focaccia', title: 'Rosemary Focaccia', photo: null, makes: '12 pieces', time: 'About 3 hr (30 min active)', category: 'Breads' },
  { slug: 'lemon-bars', title: 'Lemon Bars', photo: PHOTO_URL, makes: '24 bars', time: 'About 2 hr', category: 'Bars & brownies' },
  { slug: 'shortbread', title: 'Brown Butter Shortbread', photo: null, makes: '32 cookies', time: 'About 1 hr 30 min', category: 'Cookies' },
]

const listed = (id: number, title: string, rest: Partial<ListedRecipe>): ListedRecipe => ({
  id,
  title,
  slug: title.toLowerCase().replace(/[^a-z]+/g, '-'),
  state: 'published',
  first_published_at: '2026-11-02T10:00:00Z',
  created_at: '2026-11-01T10:00:00Z',
  pending_changes: false,
  progress: null,
  ...rest,
})

export const RECIPE_LIST: RecipeList = {
  recipes: [
    listed(12, 'Lemon Bars', { state: 'draft', first_published_at: null, progress: 'processing' }),
    listed(11, 'Pão de Queijo', { state: 'draft', first_published_at: null, progress: 'ready_to_review' }),
    listed(9, 'Fudgy Brownies', { pending_changes: true, progress: 'ready_to_publish' }),
    listed(7, 'Rosemary Focaccia', {}),
    listed(5, 'Brown Butter Shortbread', { state: 'unpublished' }),
  ],
  archived: 2,
}

export const CATEGORIES: Category[] = [
  { id: 3, name: 'Bars & brownies', recipes: 2, published: 1 },
  { id: 1, name: 'Breads', recipes: 3, published: 2 },
  { id: 4, name: 'Cookies', recipes: 1, published: 0 },
]

const noOverrides = { pan: null, bake_time: null, oven_temperature: null, stale: [] }
const scale = (overrides: Partial<Scale>): Scale => ({
  factor: 1,
  label: '1×',
  available: true,
  reason: '',
  untested_warning: false,
  pan: '8×8 square pan',
  opening_note: '',
  yield: '16 brownies',
  bake_time: '27–30 minutes',
  oven_temperature: '350°F (180°C)',
  groups: [
    {
      name: '',
      lines: [
        { item: 'Butter', amount: '170 g', hint: '' },
        { item: 'Sugar', amount: '250 g', hint: '' },
        { item: 'Eggs', amount: '3 large', hint: '' },
        { item: 'Cocoa powder', amount: '60 g', hint: '' },
      ],
    },
  ],
  overrides: null,
  ...overrides,
})
export const SCALES: Scales = {
  scales: [
    scale({
      factor: 0.5,
      label: '½×',
      available: false,
      reason: 'No standard pan fits half this recipe',
      pan: null,
      yield: '8 brownies',
      groups: [{ name: '', lines: [{ item: 'Eggs', amount: '1½ large', hint: 'whisk 2, use 75 g' }] }],
      overrides: noOverrides,
    }),
    scale({}),
    scale({
      factor: 2,
      label: '2×',
      untested_warning: true,
      pan: '9×13 rectangular pan',
      yield: '32 brownies',
      bake_time: '32–36 minutes',
      overrides: noOverrides,
    }),
  ],
  pan_options: [
    { name: 'square pan', size: '8×8' },
    { name: 'rectangular pan', size: '9×13' },
    { name: 'half sheet pan', size: '13×18' },
  ],
  no_pan: false,
}

export const BEGINNER: Revision = {
  method: [
    { number: 1, text: 'Whisk the {r1} into the {r2} until smooth.', substeps: [] },
    {
      number: 2,
      text: 'Bake on the {r4} lined with {r5} for {r3}.',
      substeps: ['Check after {r6}: the tops should be lightly golden.'],
    },
  ],
  new_references: ['r6'],
  references: { r6: { kind: 'duration', label: '12 minutes' } },
  sources: [{ url: 'https://example.com/pao', title: 'Pão de queijo tips' }],
  checks: [],
  stale: false,
}
export const EXPERT: Revision = {
  method: [{ number: 1, text: 'Whisk {r1} into {r2}. Bake on {r4} with {r5}, {r3}.', substeps: [] }],
  new_references: [],
  references: {},
  sources: [],
  checks: [],
  stale: false,
}

/** A processed draft, ready to review (Pão de Queijo). */
export const DRAFT: Draft = processedDraft()

/** The same draft with Beginner and Expert written and the scales computed. */
export const REVIEWED: Draft = {
  ...DRAFT,
  beginner: stage('done'),
  expert: stage('done'),
  revisions: { beginner: BEGINNER, expert: EXPERT },
  scales: SCALES,
}

/** A draft still being processed. */
export const PROCESSING: Draft = {
  ...DRAFT,
  processing: stage('running', 'Linking ingredients to steps…'),
  weight_lookups: null,
  working_copy: null,
}

/** A published Recipe with pending changes. */
export const PENDING: Draft = {
  ...REVIEWED,
  recipe: { ...REVIEWED.recipe, state: 'published', pending_changes: true, first_published_at: '2026-11-02T10:00:00Z' },
}

export const MILESTONE_LIST: MilestoneList = {
  recipe: { id: 11, title: 'Pão de Queijo', slug: 'pao-de-queijo', state: 'published', pending_changes: false },
  milestones: [
    { number: 3, published_at: '2026-12-01T18:20:00Z', title: 'Pão de Queijo' },
    { number: 2, published_at: '2026-11-20T09:05:00Z', title: 'Pão de Queijo' },
    { number: 1, published_at: '2026-11-02T10:00:00Z', title: 'Cheese Bread' },
  ],
}

const { issues: _issues, ...content } = DRAFT.working_copy!
export const MILESTONE: Milestone = {
  milestone: { number: 3, published_at: '2026-12-01T18:20:00Z' },
  content: { ...content, category: { ...content.category } },
  revisions: { beginner: BEGINNER, expert: EXPERT },
  scales: SCALES.scales,
  photo: PHOTO,
}

/** A callback that does nothing, for previews' event props. */
export const noop = () => {}
/** An async callback that answers at once. */
export const resolved = <T,>(value: T) => () => Promise.resolve(value)
