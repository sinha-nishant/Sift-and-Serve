import type { SupabaseClient } from '@supabase/supabase-js'
import { errorField, errorText, ok, type Schemas } from '../api'
import { kitchen } from './adminApi'

// What `GET /admin/recipes/<id>` returns (api/src/recipes_api/recipe_view.py, typed from its
// models in replies.py). FastAPI formats every number; the page only lays it out and swaps
// `{rN}` placeholders for their labels.

export type Draft = Schemas['Draft']
export type ProcessingStage = Schemas['ProcessingStage']
export type StageState = ProcessingStage['state']
// A Working copy's Reference; a Revision's own carry only their label.
export type Reference = Schemas['Reference']
export type ReferenceLabel = Schemas['ReferenceLabel']
export type Measure = Schemas['Measure']
export type Line = Schemas['Line']
export type EquipmentItem = Schemas['EquipmentItem']
export type YieldValue = Schemas['YieldValue']
export type LookedUp = Schemas['LookedUp']
export type RecipeTime = Schemas['RecipeTime']
export type WorkingCopy = Schemas['WorkingCopy']
// Where an Issues panel item can be fixed: a field ("yield", "total_time", "active_time",
// "base_pan", "category", "basics"), an Equipment item or the Equipment section ("equipment",
// with or without `id`), an Ingredient line ("line" with `id`), a Hobbyist Step ("step" with
// `number`) or the Steps ("steps"), the Ingredients section ("ingredients") or the Revisions
// ("revisions").
export type IssueTarget = Schemas['IssueTarget']
export type Issue = Schemas['Issue']
export type IssueAction = Issue['actions'][number]
// The Issues panel (spec §6): Must fix blocks Publish; Check asks the Author to confirm; FYI
// informs.
export type Issues = Schemas['Issues']
// What the Author sets for one scale (null: not overridden), and a scale as FastAPI computed it.
export type ScaleOverrides = Schemas['ScaleOverrides']
export type PanChoice = Schemas['PanChoice']
export type Scale = Schemas['Scale']
export type Scales = Schemas['Scales']
export type Lists = Schemas['Lists']
export type RevisionLevel = keyof Schemas['RevisionNotes']
export type Revision = Schemas['Revision']
export type PublishChangesStatus = Schemas['PublishChangesStatus']
export type RevisionNote = Schemas['RevisionNote']

export const SCALE_PATH: Record<number, 'half' | 'double'> = { 0.5: 'half', 2: 'double' }

const recipe = (id: string) => ({ params: { path: { recipe_id: Number(id) } } })

// The Scales step: save the Author's overrides for ½× or 2×. FastAPI recomputes the scales and
// answers with the whole draft.
export function saveOverrides(
  supabase: SupabaseClient,
  id: string,
  factor: number,
  overrides: ScaleOverrides,
): Promise<Draft> {
  return ok(
    kitchen(supabase).PUT('/recipes/api/admin/recipes/{recipe_id}/scales/{scale}', {
      params: { path: { recipe_id: Number(id), scale: SCALE_PATH[factor] } },
      body: overrides,
    }),
  )
}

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
  const { data, error, response } = await kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/edits', {
    ...recipe(id),
    body: edit,
  })
  if (!data) {
    const suggestion = errorField(error, 'suggestion')
    throw new EditRefused(errorText(error, response.status), typeof suggestion === 'string' ? suggestion : undefined)
  }
  return data
}

export async function detail(response: Response): Promise<string> {
  return errorText(await response.json().catch(() => ({})), response.status)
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
  return (await ok(kitchen(supabase).POST('/recipes/api/admin/recipes', { body: { text } }))).id
}

export function fetchDraft(supabase: SupabaseClient, id: string): Promise<Draft> {
  return ok(kitchen(supabase).GET('/recipes/api/admin/recipes/{recipe_id}', recipe(id)))
}

// Retry a failed Publishing stage: FastAPI puts it back to waiting and runs it again in the
// background, keeping the Working copy.
export async function retryStage(supabase: SupabaseClient, id: string, stage: string): Promise<void> {
  await ok(
    kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/stages/{stage}/retry', {
      params: { path: { recipe_id: Number(id), stage } },
    }),
  )
}

// Phase 2 from Review: FastAPI starts writing the Beginner and Expert Revisions in the
// background, in parallel, and answers at once.
export async function writeRevisions(supabase: SupabaseClient, id: string): Promise<void> {
  await ok(kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/revisions', recipe(id)))
}

// "Rewrite" on one level: FastAPI saves the optional instruction as a Revision note for it and
// starts writing only that level again, in the background.
export async function rewriteRevision(
  supabase: SupabaseClient,
  id: string,
  level: RevisionLevel,
  instruction: string,
): Promise<void> {
  await ok(
    kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/revisions/{level}', {
      params: { path: { recipe_id: Number(id), level } },
      body: { instruction },
    }),
  )
}

// Edit a Revision note (`text`), or remove it (null). Answers with the saved draft.
export function changeRevisionNote(
  supabase: SupabaseClient,
  id: string,
  noteId: number,
  text: string | null,
): Promise<Draft> {
  const path = '/recipes/api/admin/recipes/{recipe_id}/revision-notes/{note_id}'
  const params = { path: { recipe_id: Number(id), note_id: noteId } }
  const client = kitchen(supabase)
  return ok(text === null ? client.DELETE(path, { params }) : client.PUT(path, { params, body: { text } }))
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
  const { data, error, response } = await kitchen(supabase).POST(
    '/recipes/api/admin/recipes/{recipe_id}/publish',
    recipe(id),
  )
  if (!data) {
    const reasons = errorField(error, 'reasons')
    throw new PublishError(
      errorText(error, response.status),
      Array.isArray(reasons) ? reasons.filter((r): r is string => typeof r === 'string') : [],
    )
  }
  return data
}

// "Edit" on a published Recipe: FastAPI copies the live Recipe into pending changes (kept if
// there are some already) and answers with the Recipe's view, now with a Working copy.
export function editRecipe(supabase: SupabaseClient, id: string): Promise<Draft> {
  return ok(kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/edit', recipe(id)))
}

// The recipe page's "Edit", which knows only the slug: the same, answered with the Recipe's id.
export async function editRecipeAt(supabase: SupabaseClient, slug: string): Promise<number> {
  const params = { path: { slug } }
  return (await ok(kitchen(supabase).POST('/recipes/api/admin/slugs/{slug}/edit', { params }))).id
}

// "Discard changes": the pending changes are dropped; the live Recipe stays as it is.
export function discardChanges(supabase: SupabaseClient, id: string): Promise<Draft> {
  return ok(kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/discard', recipe(id)))
}

// "Paste": start the Working copy over from new text; Processing runs again in the background.
export async function pasteAgain(supabase: SupabaseClient, id: string, text: string): Promise<void> {
  await ok(kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/paste', { ...recipe(id), body: { text } }))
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
export type Piece<R extends ReferenceLabel = Reference> = string | { ref: string; reference: R }

export function splitReferences<R extends ReferenceLabel>(text: string, references: Record<string, R>): Piece<R>[] {
  const pieces: Piece<R>[] = []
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
