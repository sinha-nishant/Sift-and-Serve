import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { renderToString } from 'react-dom/server'
import { Route, Routes, StaticRouter } from 'react-router'
import { BASE_PATH } from '../basePath'
import { createQueryClient } from '../queryClient'
import { InitialRecipe } from '../reader/initialRecipe'
import type { ReaderRecipe } from '../reader/recipe'
import { RecipePage } from '../reader/RecipePage'

// A published Recipe's page as HTML (#82): the same components the browser runs, from the
// Reader API's page at Hobbyist 1× with grams. The browser hydrates it (main.tsx), so this must
// render what App renders at /recipes/<slug>. React escapes every text. Each page gets its own
// QueryClient: nothing one Reader's page loaded is kept for the next.
export function renderRecipePage(recipe: ReaderRecipe): string {
  const queryClient = createQueryClient()
  return renderToString(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <InitialRecipe value={recipe}>
          <StaticRouter basename={BASE_PATH} location={`${BASE_PATH}/${encodeURIComponent(recipe.slug)}`}>
            <Routes>
              <Route path="/:slug" element={<RecipePage />} />
            </Routes>
          </StaticRouter>
        </InitialRecipe>
      </QueryClientProvider>
    </StrictMode>,
  )
}
