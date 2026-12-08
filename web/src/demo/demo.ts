import { BASE_PATH } from '../basePath'

// The demo's API (api/src/recipes_api/demo.py, spec §6 Demo mode): its settings and the
// visitor's runs today, starting a run, and a run as it goes. Nothing is saved: a run is kept
// in the server's memory for an hour.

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
}

export type DemoStep = { number: number; text: string; substeps: string[] }

export type DemoRecipe = {
  title: string
  headnote: string
  yield: string
  category: string
  equipment: string[]
  groups: { name: string; lines: string[] }[]
  method: DemoStep[]
  issues: { must_fix: string[]; check: string[]; fyi: string[] }
}

export type DemoLevel = { method: DemoStep[]; sources: { url: string; title: string }[] }

export type DemoRun = {
  stages: Record<StageName, DemoStage>
  recipe: DemoRecipe | null
  levels: Partial<Record<'beginner' | 'expert', DemoLevel>>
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

export const STAGES: StageName[] = ['processing', 'beginner', 'expert']

export function runFinished(run: DemoRun): boolean {
  return STAGES.every((name) => !['waiting', 'running'].includes(run.stages[name].state))
}

export function usedText(used: number, limit: number): string {
  return `Demo runs used today: ${Math.min(used, limit)} of ${limit}`
}
