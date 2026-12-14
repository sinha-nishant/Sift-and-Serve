import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { expect, test, vi } from 'vitest'
import { RecipeListView } from './RecipeList'
import type { ListedRecipe } from './recipeStates'

// Admin moderation in the recipe list (spec §17, #89): the Admin's Unpublish lock, Release,
// Bylines in the Admin's list, and the Admin's changes shown to their Author.
function listed(fields: Partial<ListedRecipe> = {}): ListedRecipe {
  return {
    id: 7,
    title: 'Brownies',
    slug: 'brownies',
    state: 'unpublished',
    first_published_at: '2026-12-07T06:00:00Z',
    created_at: '2026-12-07T06:00:00Z',
    pending_changes: false,
    progress: null,
    byline: 'A Cook',
    locked: true,
    admin_changed: false,
    ...fields,
  }
}

function renderList(recipe: ListedRecipe, isAdmin: boolean) {
  const move = vi.fn(() => Promise.resolve({ ...recipe, locked: false }))
  render(
    <MemoryRouter>
      <RecipeListView
        isAdmin={isAdmin}
        archived={false}
        list={{ recipes: [recipe], archived: 0 }}
        onToggleArchived={() => {}}
        move={move}
        onMoved={() => {}}
      />
    </MemoryRouter>,
  )
  return { move, row: screen.getByRole('listitem') }
}

test('an Author sees their locked Recipe without Republish', () => {
  const { row } = renderList(listed(), false)

  expect(within(row).getByText('Locked by the Admin')).toBeInTheDocument()
  expect(within(row).queryByRole('button', { name: 'Republish' })).toBeNull()
  expect(within(row).getByRole('button', { name: 'Archive' })).toBeInTheDocument()
  // Their own list doesn't repeat their Byline.
  expect(within(row).queryByText('By A Cook')).toBeNull()
})

test('the Admin sees the Byline and releases a locked Recipe', async () => {
  const { move, row } = renderList(listed(), true)

  expect(within(row).getByText('By A Cook')).toBeInTheDocument()
  expect(within(row).getByRole('button', { name: 'Republish' })).toBeInTheDocument()
  fireEvent.click(within(row).getByRole('button', { name: 'Release' }))

  await waitFor(() => expect(move).toHaveBeenCalledWith(7, 'release', undefined))
})

test('an Author sees that the Admin changed their pending changes', () => {
  const { row } = renderList(listed({ state: 'published', locked: false, admin_changed: true }), false)

  expect(within(row).getByText('Changed by the Admin')).toBeInTheDocument()
  expect(within(row).queryByRole('button', { name: 'Release' })).toBeNull()
})
