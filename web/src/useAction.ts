import { QueryClientContext, useMutation, type QueryClient, type UseMutationOptions } from '@tanstack/react-query'
import { useContext, useState } from 'react'
import { createQueryClient } from './queryClient'

// useMutation for an action a view runs itself (a form's Save, a row's Archive): `isPending`
// while it is on its way, `variables` for which one, `error` once it fails (cleared when the next
// one starts) and `reset`. The page that passes the action in decides what it changes in the
// cache, so a view's action never needs the cache.
//
// Views are drawn from their props alone: the design system (.design-sync) renders them with only
// a router around them. Outside a QueryClientProvider the action keeps a client of its own.
export function useAction<TData = unknown, TVariables = void>(
  options: UseMutationOptions<TData, Error, TVariables>,
) {
  return useMutation(options, useClientOrOwn())
}

/** The app's QueryClient; outside a QueryClientProvider (the design system's views), one of the
 * component's own. */
export function useClientOrOwn(): QueryClient {
  const shared = useContext(QueryClientContext)
  const [own] = useState(() => (shared ? undefined : createQueryClient()))
  return (shared ?? own)!
}
