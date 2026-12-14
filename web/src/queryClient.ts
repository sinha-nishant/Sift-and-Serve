import { QueryClient } from '@tanstack/react-query'

// The web app's TanStack Query defaults. One client for the browser tab (App), and a new one for
// each page the server renders (server/render.tsx), so no Reader's data is shared with another.
//
// - `retry: false`: a failed request says so at once, as it always has, rather than after three
//   quiet retries.
// - `refetchOnWindowFocus: false`: coming back to the tab asks nothing again. The Kitchen's lists
//   would otherwise ask every time the Author switches windows; the pages that need fresh data
//   poll for it (refetchInterval) while something is processing.
// - `staleTime: 0` (the default): a page opened again shows what it had at once and asks again
//   behind it.
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  })
}
