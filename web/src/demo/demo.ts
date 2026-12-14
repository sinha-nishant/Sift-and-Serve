import { queryOptions } from '@tanstack/react-query'
import type { Edit } from '../admin/drafts'
import { api, errorField, type Schemas } from '../api'
import { queryKeys } from '../queryKeys'

// The demo's API (api/src/recipes_api/demo.py, spec §6 Demo mode): its settings and the
// visitor's runs today, starting a run, a run as it goes, the visitor's edits to it and
// "Rewrite with my edits". Nothing is saved: a run is kept in the server's memory for 30
// minutes after the visitor last changed it.

export type DemoConfig = Schemas['DemoConfig']
export type DemoStage = Schemas['DemoStage']
export type StageName = keyof Schemas['DemoStages']
export type StageState = DemoStage['state']

// A run: its stages, and once Processing is done the recipe in the Admin area's draft shape
// (the same Review view, lists and Revisions), so the demo shows the Author's own editor.
export type DemoRun = Schemas['DemoRun']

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

type Result<T> = { data?: T; error?: unknown; response: Response }

// The reply's data, or a DemoError with the server's words (else `fallback`).
async function demoCall<T>(call: Promise<Result<T>>, fallback: string): Promise<T> {
  const { data, error, response } = await call
  if (response.ok) return data as T
  const detail = errorField(error, 'detail')
  const used = errorField(error, 'used')
  throw new DemoError(
    (typeof detail === 'string' && detail) || fallback,
    response.status,
    typeof used === 'number' ? used : undefined,
  )
}

const run = (id: string) => ({ params: { path: { run_id: id } } })

export function fetchDemoConfig(signal?: AbortSignal): Promise<DemoConfig> {
  return demoCall(
    api.GET('/recipes/api/demo', { signal }),
    'The demo couldn’t be loaded. Refresh the page to try again.',
  )
}

// The Demo's settings, kept while the Reader browses: the page updates its runs used today in
// place (setQueryData) as runs start, so a return visit shows the count as it was left.
export const demoConfigQuery = () =>
  queryOptions({ queryKey: queryKeys.demoConfig, queryFn: ({ signal }) => fetchDemoConfig(signal) })

export function startDemoRun(text: string, captchaToken: string): Promise<Schemas['DemoStarted']> {
  return demoCall(api.POST('/recipes/api/demo/runs', { body: { text, captchaToken } }), 'The demo couldn’t start. Try again.')
}

export function fetchDemoRun(id: string, signal?: AbortSignal): Promise<DemoRun> {
  return demoCall(api.GET('/recipes/api/demo/runs/{run_id}', { ...run(id), signal }), 'The demo run couldn’t be loaded.')
}

// One Review edit to the run's recipe: the run as it is now, or the Author's refusal in words.
export function editDemoRun(id: string, edit: Edit): Promise<DemoRun> {
  return demoCall(
    api.POST('/recipes/api/demo/runs/{run_id}/edits', { ...run(id), body: edit }),
    'That edit couldn’t be saved. Try again.',
  )
}

// "Rewrite with my edits": Beginner and Expert again, from the edited recipe. Counts as a run.
export function rewriteDemoRun(id: string, captchaToken: string): Promise<Schemas['DemoRewriting']> {
  return demoCall(
    api.POST('/recipes/api/demo/runs/{run_id}/rewrite', { ...run(id), body: { captchaToken } }),
    'The rewrite couldn’t start. Try again.',
  )
}

export const STAGES: StageName[] = ['processing', 'beginner', 'expert']

export function runFinished(run: DemoRun): boolean {
  return STAGES.every((name) => !['waiting', 'running'].includes(run.stages[name].state))
}

export function usedText(used: number, limit: number): string {
  return `Demo runs used today: ${Math.min(used, limit)} of ${limit}`
}
