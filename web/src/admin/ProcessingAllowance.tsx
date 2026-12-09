import type { SupabaseClient } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'
import { adminFetch } from './adminApi'
import { detail } from './drafts'
import { errorMessage } from './signIn'

// What `GET /admin/allowance` returns (api/src/recipes_api/allowance.py): this month's
// Processing runs, against the allowance; `allowance` is null for the Admin, who has none.
export type Allowance = { used: number; allowance: number | null }

export async function fetchAllowance(supabase: SupabaseClient): Promise<Allowance> {
  const response = await adminFetch(supabase, '/allowance')
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as Allowance
}

// "Processing runs this month: x of 20" (spec §17).
export function ProcessingAllowance({ supabase }: { supabase: SupabaseClient }) {
  const [allowance, setAllowance] = useState<Allowance>()
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    fetchAllowance(supabase).then(
      (next) => !cancelled && setAllowance(next),
      (err: unknown) => !cancelled && setError(errorMessage(err)),
    )
    return () => {
      cancelled = true
    }
  }, [supabase])

  return <ProcessingAllowanceView allowance={allowance} error={error} />
}

/** Nothing while loading, and nothing for the Admin, who has no allowance. */
export function ProcessingAllowanceView({ allowance, error = '' }: { allowance?: Allowance; error?: string }) {
  if (error) return <p className="text-sm text-muted">Processing runs this month: unavailable ({error})</p>
  if (!allowance || allowance.allowance === null) return null
  return (
    <p className="text-sm">
      Processing runs this month: {allowance.used} of {allowance.allowance}
    </p>
  )
}
