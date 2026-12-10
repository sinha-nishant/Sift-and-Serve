import type { SupabaseClient } from '@supabase/supabase-js'
import { adminFetch } from './adminApi'

// What `GET /admin/recipes/<id>` returns (api/src/recipes_api/recipe_view.py). FastAPI formats
// every number; the page only lays it out and swaps `{rN}` placeholders for their labels.

export type StageState = 'waiting' | 'running' | 'done' | 'failed'

export type ProcessingStage = {
  state: StageState
  progress: string
  error: string | null
  // Shown with the error: OpenRouter credits when the AI credits are used up.
  error_link: { label: string; url: string } | null
  // Every failed stage offers Retry (spec §6, Failures).
  can_retry: boolean
  // When this run started (ISO); null before the first run. It names the run for the clock.
  started_at: string | null
  // Seconds since started_at, by the server's clock, when it answered.
  elapsed_seconds: number | null
  estimate_seconds: number
  // The top of the range when the estimate is one (Processing: about 60-90 s), else null.
  estimate_max_seconds?: number | null
}

export type Reference = {
  kind: string
  label: string
  // What it links to ("i5", "g2", "e3"), or '' for a value; the share of an ingredient used.
  target?: string
  fraction?: number
  min?: number
  max?: number
  convection?: number
  // A fixed amount's words after the number, shown as written ("cups of water").
  unit?: string
}

export type Measure = {
  kind: 'weight' | 'volume' | 'count'
  min: number
  max: number
  unit: string
  unit_plural: string
  text: string
  // Where a looked-up value came from (a page's URL, or null for water's arithmetic) and a
  // line on it; both null when the Author wrote the value.
  source: string | null
  note?: string | null
}

export type Line = {
  id: string
  item: string
  item_plural: string
  brand: string
  amount: string
  prep_note: string
  substitution_note: string
  optional: boolean
  no_measure_phrase: string
  primary: string
  measures: Measure[]
  looked_up: LookedUp[]
}

export type EquipmentItem = {
  id: string
  name: string
  size: string
  type: string
  // Proposed for the Equipment list; it joins the list at Publish.
  new: boolean
  is_base_pan: boolean
  proposed: boolean
  // Steps (any Expertise Level) and notes that link to it: while any do, it can't be removed.
  linked_from: string[]
}

export type YieldValue = { quantity: number; unit: string; unit_plural: string; kind: string }

// A weight or volume the Author didn't write: looked up after Processing, with its source (a
// page's URL, or null for water's arithmetic) and a line on where it came from.
export type LookedUp = { text: string; source: string | null; note: string }

export type RecipeTime = { minutes: number | null; text: string }

export type WorkingCopy = {
  title: string
  headnote: string
  yield: string
  yield_value: YieldValue | null
  category: { name: string; is_new: boolean }
  // The Recipe's two times, both the Author's (minutes null until filled in). Bake and cook
  // times and oven temperatures live only in the Steps.
  times: { active: RecipeTime; total: RecipeTime }
  equipment: EquipmentItem[]
  no_pan: boolean
  groups: { id: string; name: string; lines: Line[] }[]
  method: { number: number; text: string; substeps: string[] }[]
  references: Record<string, Reference>
  issues: Issues
}

// Where an Issues panel item can be fixed: a field ("yield", "total_time", "active_time",
// "base_pan", "category", "basics"), an Equipment item or the Equipment section ("equipment", with or without `id`), an
// Ingredient line ("line" with `id`), a Hobbyist Step ("step" with `number`) or the Steps
// ("steps"), or the Ingredients section ("ingredients"). Later slices may name other sections
// ("revisions").
export type IssueTarget = { field: string; id?: string; number?: number }

export type IssueAction = 'accept' | 'remove_line' | 'edit_steps' | 'edit_ingredients' | 'add_to_list'

export type Issue = {
  text: string
  target: IssueTarget
  // One-click fixes besides the link. "accept" applies the suggestion an unused line's item
  // gives, or confirms the looked-up conversions or an estimate (`name` is its field: "yield",
  // "total_time", "active_time", "pan_size"); "add_to_list" adds `name` to the Equipment list.
  actions: IssueAction[]
  name: string
}

// The Issues panel (spec §6): Must fix blocks Publish; Check asks the Author to confirm; FYI
// informs.
export type Issues = { must_fix: Issue[]; check: Issue[]; fyi: Issue[] }

export type PanChoice = { name: string; size: string; count: 1 | 2 }

// What the Author set for one scale; null means not overridden.
export type ScaleOverrides = {
  pan: PanChoice | null
  bake_time: { min: number; max: number } | null
  oven_temperature: number | null
}

// One computed scale (½×, 1× or 2×), every number formatted by FastAPI.
export type Scale = {
  factor: number
  label: string
  available: boolean
  reason: string
  untested_warning: boolean
  pan: string | null
  opening_note: string
  yield: string
  bake_time: string
  oven_temperature: string
  groups: { name: string; lines: { item: string; amount: string; hint: string }[] }[]
  // Null at 1×. `stale` names the overrides whose computed value changed since they were set.
  overrides: (ScaleOverrides & { stale: ('pan' | 'bake_time' | 'oven_temperature')[] }) | null
}

export type Scales = {
  scales: Scale[]
  pan_options: { name: string; size: string }[]
  no_pan: boolean
}

export const SCALE_PATH: Record<number, 'half' | 'double'> = { 0.5: 'half', 2: 'double' }

// The Scales step: save the Author's overrides for ½× or 2×. FastAPI recomputes the scales and
// answers with the whole draft.
export async function saveOverrides(
  supabase: SupabaseClient,
  id: string,
  factor: number,
  overrides: ScaleOverrides,
): Promise<Draft> {
  const response = await adminFetch(
    supabase,
    `/recipes/${encodeURIComponent(id)}/scales/${SCALE_PATH[factor]}`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(overrides),
    },
  )
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as Draft
}

export type Lists = {
  categories: { id: number; name: string }[]
  equipment: { id: number; name: string; type: string; sizes: string[] }[]
}

export type RevisionLevel = 'beginner' | 'expert'

// A written Revision, for Compare versions. `references` labels only its own new References
// (Beginner's added durations and sizes, listed in `new_references`); the rest are Hobbyist's.
export type Revision = {
  method: { number: number; text: string; substeps: string[] }[]
  new_references: string[]
  references: Record<string, Reference>
  // The pages Beginner's tips drew on (its Sources line).
  sources: { url: string; title: string }[]
  // Revision checks failing now (still failing after the automatic retry).
  checks: string[]
  // The Hobbyist Steps changed since it was written.
  stale: boolean
}

export type Draft = {
  recipe: {
    id: number
    title: string
    slug: string
    state: string
    slug_editable: boolean
    // Set at the first Publish and never again (an ISO time); null for a draft never published.
    first_published_at?: string | null
    // A published or unpublished Recipe's edits that aren't live yet (its Working copy): Readers
    // see the live Recipe until "Publish changes" (spec §7).
    pending_changes?: boolean
  }
  // Spec §17: the Admin changed these pending changes (shown to their Author), and the Admin's
  // Unpublish lock.
  admin_changed?: boolean
  locked?: boolean
  // The Working copy's last save; the 5 s check compares it to spot another device's save.
  version: string | null
  processing: ProcessingStage | null
  // Queued when Processing is done; null until then.
  weight_lookups: ProcessingStage | null
  working_copy: WorkingCopy | null
  lists: Lists | null
  scales?: Scales | null
  // Phase 2: the Beginner and Expert stages, null until first queued from Review.
  beginner?: ProcessingStage | null
  expert?: ProcessingStage | null
  // The Revisions written so far, by level; null until Processing is done.
  revisions?: Partial<Record<RevisionLevel, Revision>> | null
  // The Author's saved instructions for each level, in the order added: every rewrite of that
  // level sends them all.
  revision_notes?: Record<RevisionLevel, RevisionNote[]>
  // "Publish changes" under way: rewriting the stale Revisions first, or stopped with nothing
  // live because a rewrite still fails (spec §7 Rewrites). Null otherwise.
  publish_changes?: PublishChangesStatus | null
}

export type PublishChangesStatus = {
  state: 'rewriting' | 'needs_attention'
  levels: RevisionLevel[]
  reasons: string[]
}

export type RevisionNote = { id: number; text: string }

// The draft page checks the Working copy this often (spec §6): while a stage runs, and while
// the Author reviews, to spot a save from another device.
export const POLL_MS = 5000

// One Review edit (api/src/recipes_api/review.py), answered with the saved draft.
export type Edit = { op: string } & Record<string, unknown>

export class EditRefused extends Error {
  readonly suggestion?: string

  constructor(message: string, suggestion?: string) {
    super(message)
    this.suggestion = suggestion
  }
}

export async function saveEdit(supabase: SupabaseClient, id: string, edit: Edit): Promise<Draft> {
  const response = await adminFetch(supabase, `/recipes/${encodeURIComponent(id)}/edits`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(edit),
  })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as {
      detail?: unknown
      suggestion?: unknown
    }
    throw new EditRefused(
      detailText(body, response.status),
      typeof body.suggestion === 'string' ? body.suggestion : undefined,
    )
  }
  return (await response.json()) as Draft
}

// The API's reason, in words. FastAPI's own validation errors send `detail` as a list
// ([{ msg, loc, ... }]): the first one's `msg` beats a bare "HTTP 422".
function detailText(body: { detail?: unknown }, status: number): string {
  if (typeof body.detail === 'string') return body.detail
  if (Array.isArray(body.detail)) {
    const first: unknown = body.detail[0]
    const msg = first && typeof first === 'object' ? (first as { msg?: unknown }).msg : undefined
    if (typeof msg === 'string' && msg) return msg.replace(/^Value error, /, '')
  }
  return `HTTP ${status}`
}

export async function detail(response: Response): Promise<string> {
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown }
  return detailText(body, response.status)
}

// A pasted recipe longer than this is refused (api/src/recipes_api/admin.py). No maxLength on
// the box: the browser would cut a long paste short without a word.
export const MAX_PASTE_CHARACTERS = 50_000
export const TOO_LONG_TO_PASTE = "That's too long to be one recipe: keep it under 50,000 characters."

// The line under a paste box: the count once it nears the limit, the refusal past it.
export function pasteLength(text: string): { hint: string; tooLong: boolean } {
  const n = text.length
  if (n > MAX_PASTE_CHARACTERS) return { hint: TOO_LONG_TO_PASTE, tooLong: true }
  if (n >= MAX_PASTE_CHARACTERS * 0.9)
    return { hint: `${n.toLocaleString('en-US')} of 50,000 characters.`, tooLong: false }
  return { hint: '', tooLong: false }
}

// "Process my recipe": FastAPI starts Processing in the background and answers with the id.
export async function processRecipe(supabase: SupabaseClient, text: string): Promise<number> {
  const response = await adminFetch(supabase, '/recipes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  })
  if (!response.ok) throw new Error(await detail(response))
  return ((await response.json()) as { id: number }).id
}

export async function fetchDraft(supabase: SupabaseClient, id: string): Promise<Draft> {
  const response = await adminFetch(supabase, `/recipes/${encodeURIComponent(id)}`)
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as Draft
}

// Retry a failed Publishing stage: FastAPI puts it back to waiting and runs it again in the
// background, keeping the Working copy.
export async function retryStage(supabase: SupabaseClient, id: string, stage: string): Promise<void> {
  const response = await adminFetch(
    supabase,
    `/recipes/${encodeURIComponent(id)}/stages/${encodeURIComponent(stage)}/retry`,
    { method: 'POST' },
  )
  if (!response.ok) throw new Error(await detail(response))
}

// Phase 2 from Review: FastAPI starts writing the Beginner and Expert Revisions in the
// background, in parallel, and answers at once.
export async function writeRevisions(supabase: SupabaseClient, id: string): Promise<void> {
  const response = await adminFetch(supabase, `/recipes/${encodeURIComponent(id)}/revisions`, {
    method: 'POST',
  })
  if (!response.ok) throw new Error(await detail(response))
}

// "Rewrite" on one level: FastAPI saves the optional instruction as a Revision note for it and
// starts writing only that level again, in the background.
export async function rewriteRevision(
  supabase: SupabaseClient,
  id: string,
  level: RevisionLevel,
  instruction: string,
): Promise<void> {
  const response = await adminFetch(supabase, `/recipes/${encodeURIComponent(id)}/revisions/${level}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ instruction }),
  })
  if (!response.ok) throw new Error(await detail(response))
}

// Edit a Revision note (`text`), or remove it (null). Answers with the saved draft.
export async function changeRevisionNote(
  supabase: SupabaseClient,
  id: string,
  noteId: number,
  text: string | null,
): Promise<Draft> {
  const response = await adminFetch(
    supabase,
    `/recipes/${encodeURIComponent(id)}/revision-notes/${noteId}`,
    text === null
      ? { method: 'DELETE' }
      : {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text }),
        },
  )
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as Draft
}

// Publish: FastAPI makes the Working copy live and saves a Milestone, answering with the
// Recipe's new view. A refusal (409) also lists each thing still blocking it.
export class PublishError extends Error {
  readonly reasons: string[]
  constructor(message: string, reasons: string[]) {
    super(message)
    this.name = 'PublishError'
    this.reasons = reasons
  }
}

export async function publishRecipe(supabase: SupabaseClient, id: string): Promise<Draft> {
  const response = await adminFetch(supabase, `/recipes/${encodeURIComponent(id)}/publish`, {
    method: 'POST',
  })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: unknown; reasons?: unknown }
    const message = detailText(body, response.status)
    const reasons = Array.isArray(body.reasons) ? body.reasons.filter((r) => typeof r === 'string') : []
    throw new PublishError(message, reasons)
  }
  return (await response.json()) as Draft
}

// "Edit" on a published Recipe: FastAPI copies the live Recipe into pending changes (kept if
// there are some already) and answers with the Recipe's view, now with a Working copy.
export async function editRecipe(supabase: SupabaseClient, id: string): Promise<Draft> {
  const response = await adminFetch(supabase, `/recipes/${encodeURIComponent(id)}/edit`, { method: 'POST' })
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as Draft
}

// The recipe page's "Edit", which knows only the slug: the same, answered with the Recipe's id.
export async function editRecipeAt(supabase: SupabaseClient, slug: string): Promise<number> {
  const response = await adminFetch(supabase, `/slugs/${encodeURIComponent(slug)}/edit`, { method: 'POST' })
  if (!response.ok) throw new Error(await detail(response))
  return ((await response.json()) as { id: number }).id
}

// "Discard changes": the pending changes are dropped; the live Recipe stays as it is.
export async function discardChanges(supabase: SupabaseClient, id: string): Promise<Draft> {
  const response = await adminFetch(supabase, `/recipes/${encodeURIComponent(id)}/discard`, { method: 'POST' })
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as Draft
}

// "Paste": start the Working copy over from new text; Processing runs again in the background.
export async function pasteAgain(supabase: SupabaseClient, id: string, text: string): Promise<void> {
  const response = await adminFetch(supabase, `/recipes/${encodeURIComponent(id)}/paste`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  })
  if (!response.ok) throw new Error(await detail(response))
}

// Whether the 5 s check saw the Recipe move on as a whole: published, its pending changes made,
// discarded or published, or "Publish changes" moving along. Then the page shows it afresh.
export function recipeMoved(current: Draft, next: Draft): boolean {
  const part = (d: Draft) =>
    JSON.stringify([d.recipe.state, d.recipe.pending_changes ?? false, d.publish_changes ?? null])
  return part(current) !== part(next)
}

// What the 5 s check takes from FastAPI while the Author reviews: the Revision stages, the
// Revisions, their notes and the issues (which list Revision checks). The rest of the Working copy stays as
// shown, so nothing the Author is editing is replaced.
export function withRevisions(current: Draft, next: Draft): Draft {
  return {
    ...current,
    beginner: next.beginner,
    expert: next.expert,
    revisions: next.revisions,
    revision_notes: next.revision_notes,
    working_copy:
      current.working_copy && next.working_copy
        ? { ...current.working_copy, issues: next.working_copy.issues }
        : current.working_copy,
  }
}

export function revisionsChanged(current: Draft, next: Draft): boolean {
  // A running stage's elapsed_seconds moves on every check; its clock ticks on the page anyway.
  const stage = (s: ProcessingStage | null | undefined) => s && { ...s, elapsed_seconds: null }
  const part = (d: Draft) =>
    JSON.stringify([
      stage(d.beginner),
      stage(d.expert),
      d.revisions,
      d.revision_notes,
      d.working_copy?.issues,
    ])
  return part(current) !== part(next)
}

function stageFinished(stage: ProcessingStage | null): boolean {
  return stage === null || stage.state === 'done' || stage.state === 'failed'
}

// Phase 1 is finished when Processing failed (the lookups then never start), or when both
// Processing and the weight lookups after it are done or failed.
export function isFinished(draft: Pick<Draft, 'processing' | 'weight_lookups'>): boolean {
  if (draft.processing?.state === 'failed') return true
  return stageFinished(draft.processing) && stageFinished(draft.weight_lookups ?? null)
}

// A running stage's clock, in the browser's milliseconds: `start` is placed once per run (its
// started_at), from the server's elapsed_seconds when the run is first seen, so a browser clock
// that is off doesn't matter and later checks don't move it. `seenAt` is the latest check.
export type StageClock = { run: string; start: number; seenAt: number }

export function nextClock(
  previous: StageClock | undefined,
  stage: ProcessingStage | null,
  seenAt: number,
): StageClock | undefined {
  if (stage?.state !== 'running' || stage.started_at === null || stage.elapsed_seconds === null) {
    return undefined
  }
  const run = stage.started_at
  const start = previous?.run === run ? previous.start : seenAt - stage.elapsed_seconds * 1000
  return { run, start, seenAt }
}

// Seconds on the clock at `now`; never before the latest check, so a check never pulls it back.
export function clockSeconds(clock: StageClock, now: number): number {
  return Math.max(0, Math.floor((Math.max(now, clock.seenAt) - clock.start) / 1000))
}

// Step text split into plain text and References: "Bake for {r3}." →
// ["Bake for ", {ref: "r3"}, "."]. Unknown placeholders stay as text.
export type Piece = string | { ref: string; reference: Reference }

export function splitReferences(text: string, references: Record<string, Reference>): Piece[] {
  const pieces: Piece[] = []
  let last = 0
  for (const match of text.matchAll(/\{(r\d+)\}/g)) {
    const reference = references[match[1]]
    if (!reference) continue
    if (match.index > last) pieces.push(text.slice(last, match.index))
    pieces.push({ ref: match[1], reference })
    last = match.index + match[0].length
  }
  if (last < text.length) pieces.push(text.slice(last))
  return pieces
}

// A stage's estimate as the page says it: "60 s", or "60-90 s" for a range.
export function estimateText(stage: { estimate_seconds: number; estimate_max_seconds?: number | null }): string {
  return stage.estimate_max_seconds
    ? `${stage.estimate_seconds}-${stage.estimate_max_seconds} s`
    : `${stage.estimate_seconds} s`
}
