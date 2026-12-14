import type { SupabaseClient } from '@supabase/supabase-js'
import { useQuery } from '@tanstack/react-query'
import { ok, type Schemas } from '../api'
import { queryKeys } from '../queryKeys'
import { kitchen } from './adminApi'
import { errorMessage } from './signIn'

// What `GET /admin/allowance` returns (api/src/recipes_api/allowance.py): this month's
// Processing runs, against the allowance; `allowance` is null for the Admin, who has none.
export type Allowance = Schemas['Allowance']

export function fetchAllowance(supabase: SupabaseClient): Promise<Allowance> {
  return ok(kitchen(supabase).GET('/recipes/api/admin/allowance'))
}

// "Processing runs this month: x of 20" (spec §17).
export function ProcessingAllowance({ supabase }: { supabase: SupabaseClient }) {
  const allowance = useQuery({ queryKey: queryKeys.allowance, queryFn: () => fetchAllowance(supabase) })
  return (
    <ProcessingAllowanceView
      allowance={allowance.data}
      error={allowance.error ? errorMessage(allowance.error) : ''}
    />
  )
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
