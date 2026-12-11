// Sample data for the design-sync previews (.design-sync/previews/*.tsx). Built on the web
// tests' own fixtures, so the previews keep the API's real shapes: a change there that breaks a
// sample fails the typecheck in .design-sync/build.sh instead of drifting silently.

import type { AuthorsList } from '../web/src/admin/authors'
import type { Category } from '../web/src/admin/categories'
import type { Draft, Revision, Scale, Scales } from '../web/src/admin/drafts'
import type { Milestone, MilestoneList } from '../web/src/admin/milestones'
import type { Photo } from '../web/src/admin/photos'
import type { Allowance } from '../web/src/admin/ProcessingAllowance'
import type { ListedRecipe, RecipeList } from '../web/src/admin/recipeStates'
import { processedDraft, stage } from '../web/src/admin/testDraft'
import type { RecipeCard } from '../web/src/reader/home'
import { BROWNIES } from '../web/src/reader/testRecipe'
import type { Timer } from '../web/src/reader/timerStore'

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
  { slug: 'pao-de-queijo', title: 'Pão de Queijo', photo: PHOTO_URL, makes: '30 pieces', time: 'About 4 hr (1 hr 15 min active)', category: 'Breads', byline: 'A Cook' },
  { slug: 'brownies', title: 'Fudgy Brownies', photo: PHOTO_URL, makes: '16 brownies', time: 'About 1 hr', category: 'Bars & brownies', byline: 'A Cook' },
  { slug: 'focaccia', title: 'Rosemary Focaccia', photo: null, makes: '12 pieces', time: 'About 3 hr (30 min active)', category: 'Breads', byline: 'Marco Bellini' },
  { slug: 'lemon-bars', title: 'Lemon Bars', photo: PHOTO_URL, makes: '24 bars', time: 'About 2 hr', category: 'Bars & brownies', byline: 'A Cook' },
  { slug: 'shortbread', title: 'Brown Butter Shortbread', photo: null, makes: '32 cookies', time: 'About 1 hr 30 min', category: 'Cookies', byline: 'Ana Ribeiro' },
]

const listed = (id: number, title: string, rest: Partial<ListedRecipe>): ListedRecipe => ({
  id,
  title,
  slug: title.toLowerCase().replace(/[^a-z]+/g, '-'),
  state: 'published',
  first_published_at: '2026-11-02T10:00:00Z',
  created_at: '2026-11-01T10:00:00Z',
  byline: 'A Cook',
  locked: false,
  admin_changed: false,
  pending_changes: false,
  progress: null,
  ...rest,
})

export const RECIPE_LIST: RecipeList = {
  recipes: [
    listed(12, 'Lemon Bars', { state: 'draft', first_published_at: null, progress: 'processing' }),
    listed(11, 'Pão de Queijo', { state: 'draft', first_published_at: null, progress: 'ready_to_review' }),
    listed(9, 'Fudgy Brownies', { pending_changes: true, admin_changed: true, progress: 'ready_to_publish' }),
    listed(7, 'Rosemary Focaccia', { byline: 'Marco Bellini' }),
    listed(5, 'Brown Butter Shortbread', { state: 'unpublished', byline: 'Ana Ribeiro', locked: true }),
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
    { number: 3, published_at: '2026-12-01T18:20:00Z', title: 'Pão de Queijo', by_the_admin: true },
    { number: 2, published_at: '2026-11-20T09:05:00Z', title: 'Pão de Queijo', by_the_admin: false },
    { number: 1, published_at: '2026-11-02T10:00:00Z', title: 'Cheese Bread', by_the_admin: false },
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

/** The Admin's Authors page: Authors (one removed), open Invitations and Waitlist requests. */
export const AUTHORS: AuthorsList = {
  authors: [
    { user_id: 'b6f1c2d0-0001', byline: 'A Cook', is_admin: true, removed_at: null, recipes: 4 },
    { user_id: 'b6f1c2d0-0002', byline: 'Ana Ribeiro', is_admin: false, removed_at: null, recipes: 1 },
    { user_id: 'b6f1c2d0-0003', byline: 'Marco Bellini', is_admin: false, removed_at: null, recipes: 1 },
    { user_id: 'b6f1c2d0-0004', byline: 'Sam Lee', is_admin: false, removed_at: '2026-11-28T16:40:00Z', recipes: 0 },
  ],
  invitations: [{ id: 21, email: 'priya@example.com', byline: 'Priya Nair', invited_at: '2026-12-06T12:00:00Z' }],
  waitlist: [
    { id: 34, email: 'jordan@example.com', name: 'Jordan Hale', requested_at: '2026-12-08T08:15:00Z' },
    { id: 35, email: 'tomoko@example.com', name: 'Tomoko Sato', requested_at: '2026-12-09T19:30:00Z' },
  ],
}

/** An Author's Processing runs this month, against their allowance (null for the Admin). */
export const ALLOWANCE: Allowance = { used: 3, allowance: 20 }

/** A callback that does nothing, for previews' event props. */
export const noop = () => {}
/** An async callback that answers at once. */
export const resolved = <T,>(value: T) => () => Promise.resolve(value)

/** Stands in for Cloudflare Turnstile in previews and designs: the widget as a visitor sees it
 * once the check passes, with no script loaded (the real one shows "Invalid sitekey" for a
 * sample key, and its network traffic never settles for a capture). The app's Turnstile
 * component uses `window.turnstile` when it already exists. Call it before rendering. */
export function stubTurnstile() {
  if (typeof window === 'undefined' || window.turnstile) return
  window.turnstile = {
    render(container, options) {
      const box = document.createElement('div')
      box.style.cssText =
        'box-sizing:border-box;width:300px;height:65px;display:flex;align-items:center;gap:10px;' +
        'padding:0 14px;border:1px solid #e0e0e0;border-radius:4px;background:#fafafa;' +
        'font:14px system-ui,sans-serif;color:#232323'
      box.innerHTML =
        '<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><circle cx="13" cy="13" r="13" fill="#1a8a3a"/>' +
        '<path d="M7.5 13.5l3.5 3.5 7.5-8" stroke="#fff" stroke-width="2.4" fill="none"/></svg><span>Success!</span>'
      container.append(box)
      setTimeout(() => options.callback('sample-token'), 0)
      return 'sample-widget'
    },
    reset() {},
    remove() {},
  }
}

// Step timers. The timer components read the timers saved in this browser, so a preview saves
// its own set before it mounts (one set per page: every story on the page shares it). The slugs
// differ from BROWNIES' so RecipeView's pills stay idle on its own page.
const MINUTE = 60_000
type TimerSeed = Omit<Timer, 'endsAt' | 'pausedLeft' | 'extended'> & {
  /** Minutes left; negative for a timer that ended that long ago. */
  left: number
  paused?: boolean
  extended?: boolean
}
export function saveTimers(seeds: TimerSeed[]) {
  const now = Date.now()
  const timers: Timer[] = seeds.map(({ left, paused, extended, ...t }) => ({
    ...t,
    endsAt: now + left * MINUTE,
    pausedLeft: paused ? left * MINUTE : null,
    extended: extended ?? false,
  }))
  localStorage.setItem('recipes-timers', JSON.stringify(timers))
}
