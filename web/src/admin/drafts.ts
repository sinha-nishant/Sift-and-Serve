import type { SupabaseClient } from '@supabase/supabase-js'
import { adminFetch } from './adminApi'

// What `GET /admin/recipes/<id>` returns (api/src/recipes_api/recipe_view.py). FastAPI formats
// every number; the page only lays it out and swaps `{rN}` placeholders for their labels.

export type StageState = 'waiting' | 'running' | 'done' | 'failed'

export type ProcessingStage = {
  state: StageState
  progress: string
  error: string | null
  // Shown with the error: Gateway billing when the AI budget is spent.
  error_link: { label: string; url: string } | null
  // Every failed stage offers Retry (spec §6, Failures).
  can_retry: boolean
  elapsed_seconds: number | null
  estimate_seconds: number
}

export type Reference = { kind: string; label: string }

export type WorkingCopy = {
  title: string
  headnote: string
  yield: string
  category: { name: string; is_new: boolean }
  times: { kind: string; text: string }[]
  equipment: { name: string; size: string; type: string; is_base_pan: boolean; proposed: boolean }[]
  no_pan: boolean
  groups: {
    name: string
    lines: {
      item: string
      brand: string
      amount: string
      prep_note: string
      substitution_note: string
      optional: boolean
    }[]
  }[]
  method: { text: string; substeps: string[] }[]
  references: Record<string, Reference>
  issues: { must_fix: string[]; check: string[] }
}

export type Draft = {
  recipe: { id: number; title: string; slug: string; state: string }
  processing: ProcessingStage | null
  working_copy: WorkingCopy | null
}

// The draft page checks the Working copy this often while a stage runs (spec §6).
export const POLL_MS = 5000

export async function detail(response: Response): Promise<string> {
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown }
  return typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`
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

export function isFinished(stage: ProcessingStage | null): boolean {
  return stage === null || stage.state === 'done' || stage.state === 'failed'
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
