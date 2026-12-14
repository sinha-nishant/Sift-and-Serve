import type { SupabaseClient } from '@supabase/supabase-js'
import { useQuery } from '@tanstack/react-query'
import { queryKeys } from '../queryKeys'
import { fetchStorageUsed, formatBytes, type StorageUsed as Used } from './photos'
import { errorMessage } from './signIn'

// Storage used by photos (spec §9), against the free plan's 1 GB, with a warning from 80%.
export function StorageUsed({ supabase }: { supabase: SupabaseClient }) {
  const used = useQuery({ queryKey: queryKeys.storageUsed, queryFn: () => fetchStorageUsed(supabase) })
  return <StorageUsedView used={used.data} error={used.error ? errorMessage(used.error) : ''} />
}

/** Storage used by photos against the free plan's 1 GB; a warning from 80%. Nothing while
 * `used` is loading. */
export function StorageUsedView({ used, error = '' }: { used?: Used; error?: string }) {
  if (error) return <p className="text-sm text-muted">Storage used: unavailable ({error})</p>
  if (!used) return null
  return (
    <div className="text-sm">
      <p>
        Storage used: {formatBytes(used.used_bytes)} of {formatBytes(used.limit_bytes)}
      </p>
      {used.warn && (
        <p role="alert" className="text-warn">
          Photos use over 80% of the 1 GB Storage on Supabase’s free plan.
        </p>
      )}
    </div>
  )
}
