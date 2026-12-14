import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode, useEffect, useState } from 'react'
import { RouterProvider, type RouterProviderProps } from 'react-router'
import { createQueryClient } from './queryClient'
import { InitialRecipe } from './reader/initialRecipe'
import type { ReaderRecipe } from './reader/recipe'

type AppProps = { router: RouterProviderProps['router']; initialRecipe?: ReaderRecipe }

// The whole web app, as main.tsx starts it: with the page the server rendered, when there is one.
export function App({ router, initialRecipe }: AppProps) {
  // One cache for the browser tab: what a page loaded is there when the Reader or Author comes back.
  const [queryClient] = useState(createQueryClient)
  // The embedded page is for the first view only: once the reader moves on, it may be stale (the
  // Author edits and republishes), so a later visit asks the API.
  const [initial, setInitial] = useState(initialRecipe)
  useEffect(() => {
    if (!initial) return
    const first = router.state.location.key
    return router.subscribe((state) => {
      if (state.location.key !== first) setInitial(undefined)
    })
  }, [router, initial])

  return (
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <InitialRecipe value={initial}>
          <RouterProvider router={router} />
        </InitialRecipe>
      </QueryClientProvider>
    </StrictMode>
  )
}
