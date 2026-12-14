import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, type RenderOptions } from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'

// Tests get a fresh QueryClient each, so nothing one test loaded is cached for the next, and no
// retries, so a refused request fails at once.
export function testQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, refetchOnWindowFocus: false, gcTime: Infinity },
      mutations: { retry: false },
    },
  })
}

/** Testing Library's render, inside a fresh QueryClientProvider (kept on rerender). */
export function renderWithQuery(ui: ReactElement, options: RenderOptions & { client?: QueryClient } = {}) {
  const { client = testQueryClient(), ...rest } = options
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, ...render(ui, { wrapper, ...rest }) }
}
