import type { Draft, Edit, Revision, RevisionLevel } from '../admin/drafts'
import { BASE_PATH } from '../basePath'

// The demo's API (api/src/recipes_api/demo.py, spec §6 Demo mode): its settings and the
// visitor's runs today, starting a run, a run as it goes, the visitor's edits to it and
// "Rewrite with my edits". Nothing is saved: a run is kept in the server's memory for 30
// minutes after the visitor last changed it.

export type DemoConfig = {
  available: boolean
  siteKey: string | null
  used: number
  limit: number
}

export type StageName = 'processing' | 'beginner' | 'expert'
export type StageState = 'waiting' | 'running' | 'done' | 'failed' | 'skipped'

export type DemoStage = {
  state: StageState
  progress: string
  error: string
  elapsed_seconds: number | null
  estimate_seconds: number
  estimate_max_seconds?: number | null
}

// A run: its stages, and once Processing is done the recipe in the Admin area's draft shape
// (the same Review view, lists and Revisions), so the demo shows the Author's own editor.
export type DemoRun = Pick<Draft, 'working_copy' | 'lists'> & {
  stages: Record<StageName, DemoStage>
  recipe: Draft['recipe'] | null
  revisions: Partial<Record<RevisionLevel, Revision>> | null
}

const API = `${BASE_PATH}/api/demo`

// A refused or failed call, with the server's words when it gave some.
export class DemoError extends Error {
  name = 'DemoError'
  readonly status: number
  readonly used?: number
  constructor(message: string, status: number, used?: number) {
    super(message)
    this.status = status
    this.used = used
  }
}

async function failure(response: Response, fallback: string): Promise<DemoError> {
  let detail = ''
  let used: number | undefined
  try {
    const body = (await response.json()) as { detail?: unknown; used?: unknown }
    if (typeof body.detail === 'string') detail = body.detail
    if (typeof body.used === 'number') used = body.used
  } catch {
    // Not the API's JSON: the fallback words.
  }
  return new DemoError(detail || fallback, response.status, used)
}

export async function fetchDemoConfig(signal?: AbortSignal): Promise<DemoConfig> {
  const response = await fetch(API, { signal })
  if (!response.ok) throw await failure(response, 'The demo couldn’t be loaded. Refresh the page to try again.')
  return (await response.json()) as DemoConfig
}

export async function startDemoRun(text: string, captchaToken: string): Promise<{ id: string; used: number }> {
  const response = await fetch(`${API}/runs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, captchaToken }),
  })
  if (!response.ok) throw await failure(response, 'The demo couldn’t start. Try again.')
  return (await response.json()) as { id: string; used: number }
}

export async function fetchDemoRun(id: string, signal?: AbortSignal): Promise<DemoRun> {
  const response = await fetch(`${API}/runs/${encodeURIComponent(id)}`, { signal })
  if (!response.ok) throw await failure(response, 'The demo run couldn’t be loaded.')
  return (await response.json()) as DemoRun
}

// One Review edit to the run's recipe: the run as it is now, or the Author's refusal in words.
export async function editDemoRun(id: string, edit: Edit): Promise<DemoRun> {
  const response = await fetch(`${API}/runs/${encodeURIComponent(id)}/edits`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(edit),
  })
  if (!response.ok) throw await failure(response, 'That edit couldn’t be saved. Try again.')
  return (await response.json()) as DemoRun
}

// "Rewrite with my edits": Beginner and Expert again, from the edited recipe. Counts as a run.
export async function rewriteDemoRun(id: string, captchaToken: string): Promise<DemoRun & { used: number }> {
  const response = await fetch(`${API}/runs/${encodeURIComponent(id)}/rewrite`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ captchaToken }),
  })
  if (!response.ok) throw await failure(response, 'The rewrite couldn’t start. Try again.')
  return (await response.json()) as DemoRun & { used: number }
}

export const STAGES: StageName[] = ['processing', 'beginner', 'expert']

export function runFinished(run: DemoRun): boolean {
  return STAGES.every((name) => !['waiting', 'running'].includes(run.stages[name].state))
}

export function usedText(used: number, limit: number): string {
  return `Demo runs used today: ${Math.min(used, limit)} of ${limit}`
}
