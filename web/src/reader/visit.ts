import { useCallback, useState } from 'react'

// A recipe page's pages stay fresh for the rest of the visit once loaded: switching back to a
// Level, scale or chat view already seen asks nothing. A page loaded on an earlier visit is shown
// at once on the next and asked for again behind it, as the Author may have republished since.
// The page the server rendered counts as loaded on this visit, so hydrating asks nothing.
export function useVisitStaleTime(): (query: { state: { dataUpdatedAt: number } }) => number {
  const [visitStart] = useState(() => Date.now())
  return useCallback((query) => (query.state.dataUpdatedAt >= visitStart ? Infinity : 0), [visitStart])
}
