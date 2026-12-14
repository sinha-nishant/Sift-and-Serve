import { screen, within } from '@testing-library/react'
import { renderWithQuery } from '../../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { RecipeView } from '../RecipePage'
import type { ReaderRecipe } from '../recipe'
import { BROWNIES } from '../testRecipe'
import { CHAT_BROWNIES } from './testChatPage'

// Recipe chat's sage marks (spec-reader-chat §3.5) on a chat page JSON in `chat_page.py`'s shape:
// the page only styles what the API marked.

vi.mock('../../admin/supabase', () => ({
  getSupabase: async () => ({ auth: { getSession: async () => ({ data: { session: null } }) } }),
}))

afterEach(() => {
  vi.unstubAllGlobals()
})

function show(recipe: ReaderRecipe) {
  // chat/config says chat is off: no launcher.
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json({ available: false }))))
  const router = createMemoryRouter(
    [
      {
        path: '/:slug',
        element: (
          <RecipeView
            loaded={{ kind: 'found', recipe }}
            choices={{ level: 'hobbyist', factor: 1, grams: true }}
            busy={false}
            switchFailed={false}
            onChoose={() => {}}
          />
        ),
      },
    ],
    { initialEntries: ['/brownies'] },
  )
  renderWithQuery(<RouterProvider router={router} />)
}

const ingredients = () => screen.getByRole('region', { name: 'Ingredients' })
const lineOf = (name: string) =>
  within(ingredients())
    .getAllByRole('listitem')
    .find((li) => li.textContent?.includes(name))!

test('a changed Step word is an <ins> in sage with the hidden words around it', () => {
  show(CHAT_BROWNIES)
  const step = screen.getByRole('article', { name: 'Step 1' })
  const ins = step.querySelector('ins')!
  expect(ins.textContent).toBe('changed: Whisk end of change')
  expect(ins).toHaveClass('text-sage', 'font-medium')
  expect(ins).toHaveAttribute('data-chat-mark')
  expect(within(ins).getByText('changed:', { exact: false })).toHaveClass('sr-only')
  expect(within(ins).getByText('end of change', { exact: false })).toHaveClass('sr-only')
})

test('a Reference to a dropped item keeps its Original label, struck through with a hidden “removed:”', () => {
  show(CHAT_BROWNIES)
  const step = screen.getByRole('article', { name: 'Step 1' })
  const del = step.querySelector('del')!
  expect(del.textContent).toBe('removed: sieve')
  expect(del).toHaveClass('line-through', 'opacity-55')
  expect(del).toHaveAttribute('data-chat-mark')
})

test('a changed bold time stays bold and is sage; a changed wait keeps its pill with sage time', () => {
  show(CHAT_BROWNIES)
  const step = screen.getByRole('article', { name: 'Step 2' })
  const temperature = within(step).getByText('325°F (165°C)')
  expect(temperature.closest('strong')).not.toBeNull()
  expect(temperature.closest('ins')).toHaveClass('text-sage', 'font-semibold')
  // The pill's label replaces its text, so it says the wait changed.
  const pill = within(step).getByRole('button', { name: 'changed: Start a 30 minutes timer' })
  expect(pill.querySelector('ins')).toHaveClass('text-sage')
})

test('a changed line marks only its changed runs; its amount is bold sage', () => {
  show(CHAT_BROWNIES)
  const line = lineOf('Dark chocolate')
  expect(line).toHaveAttribute('data-chat-mark')
  expect(line.textContent).toMatch(/^Changed: /)
  const runs = line.querySelectorAll('ins')
  expect([...runs].map((ins) => ins.textContent)).toEqual(['changed: 150 g end of change'])
  expect(runs[0]!.closest('strong')).not.toBeNull()
  expect(runs[0]).toHaveClass('text-sage', 'font-semibold')
  // The name and prep note are unchanged: plain.
  expect(within(line).getByText('Dark chocolate').closest('ins')).toBeNull()
})

test('an added line is sage whole; a removed one stays in place, struck at 55%', () => {
  show(CHAT_BROWNIES)
  const added = lineOf('Butter')
  expect(added.textContent).toMatch(/^Added: /)
  expect(within(added).getByText('Butter').closest('.text-sage')).not.toBeNull()
  expect(added).toHaveAttribute('data-chat-mark')

  const removed = lineOf('Coconut oil')
  expect(removed.textContent).toMatch(/^Removed: /)
  expect(within(removed).getByText('Coconut oil').closest('.line-through')).toHaveClass('opacity-55')
  expect(removed).toHaveAttribute('data-chat-mark')
  // Its place in the list is kept.
  const names = within(ingredients())
    .getAllByRole('listitem')
    .map((li) => li.textContent?.replace(/^(Added|Changed|Removed): /, ''))
  expect(names.slice(0, 3).map((t) => t?.split(' ').at(-1))).toEqual(['chopped', 'oil', 'melted'])
  // No "*" and no Sources for the chat's lines.
  expect(screen.queryByRole('link', { name: 'Looked up: see Sources' })).toBeNull()
  expect(screen.queryByRole('heading', { name: 'Sources' })).toBeNull()
})

test('Equipment: the removed tile is grey, faint and struck; the added one is on sage', () => {
  show(CHAT_BROWNIES)
  const tiles = within(screen.getByRole('list', { name: 'Special Equipment' })).getAllByRole('listitem')
  const [, , sieve, whisk] = tiles
  expect(sieve!.textContent).toBe('Removed: sieve')
  expect(sieve).toHaveClass('opacity-45', 'grayscale')
  expect(within(sieve!).getByText('sieve')).toHaveClass('line-through')
  expect(sieve).toHaveAttribute('data-chat-mark')
  expect(whisk!.textContent).toBe('Added: whisk')
  expect(whisk!.querySelector('.bg-sage-soft')).toHaveClass('border-sage-line')
  expect(within(whisk!).getByText('whisk')).toHaveClass('text-sage', 'font-semibold')
  expect(whisk).toHaveAttribute('data-chat-mark')
  // Unchanged tiles are as on the live page.
  expect(tiles[0]).not.toHaveAttribute('data-chat-mark')
  expect(tiles[0]!.textContent).toBe('8×8 square pan')
})

test('“You’ll need” chips for a changed or added ingredient take the added tile’s look', () => {
  show(CHAT_BROWNIES)
  const step = screen.getByRole('article', { name: 'Step 1' })
  const chips = within(within(step).getByRole('list', { name: 'You’ll need' })).getAllByRole('listitem')
  expect(chips.map((chip) => chip.textContent)).toEqual(['Changed: 150 g dark chocolate', 'Added: 113 g butter'])
  for (const chip of chips) {
    expect(chip).toHaveClass('bg-sage-soft', 'border-sage-line')
    expect(chip).toHaveAttribute('data-chat-mark')
  }
})

test('the live page has no marks at all', () => {
  show(BROWNIES)
  expect(document.querySelector('[data-chat-mark]')).toBeNull()
  expect(document.querySelector('ins, del')).toBeNull()
})
