import type { SupabaseClient } from '@supabase/supabase-js'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { queryKeys } from '../queryKeys'
import { categoriesQuery, type Category } from './categories'
import { POLL_MS } from './drafts'
import {
  ChoiceNeeded,
  fetchRecipes,
  moveRecipe,
  PROGRESS_TEXT,
  STATE_TEXT,
  type ListedRecipe,
  type Move,
  type RecipeList as List,
  type RepublishChoice,
} from './recipeStates'
import { errorMessage } from './signIn'
import { cardButtonClass, cardSecondaryButtonClass, secondaryButtonClass } from '../buttons'
import { ErrorText } from './ui'
import { useAction } from '../useAction'

// The Admin recipe list (spec §6, §7): every Recipe with its state, a "Pending changes" mark and
// where its Publishing flow stands. From here the Author unpublishes and republishes published
// Recipes, and archives and unarchives draft or unpublished ones. Archived Recipes are behind
// the "Archived" filter. Nothing is ever deleted. While anything is processing, the list checks
// again every 5 s.
export function RecipeList({ supabase, isAdmin = false }: { supabase: SupabaseClient; isAdmin?: boolean }) {
  const queryClient = useQueryClient()
  const [archived, setArchived] = useState(false)
  // `?category=<id>`: the Categories page's link to one Category's Recipes.
  const [params] = useSearchParams()
  const categoryParam = Number(params.get('category'))
  const category = Number.isInteger(categoryParam) && categoryParam > 0 ? categoryParam : undefined

  // The Category's name, from the Categories list (`select` picks it out).
  const named = useQuery({
    ...categoriesQuery(supabase),
    enabled: category !== undefined,
    select: (all: Category[]) => all.find((c) => c.id === category)?.name ?? 'this Category',
  })
  const categoryName = named.isError ? 'this Category' : named.data

  // While anything is processing the list asks again every 5 s, and stops by itself when
  // nothing is; a check that failed keeps the list it had, and the next one still comes.
  const key = queryKeys.recipeList(archived, category)
  const listed = useQuery({
    queryKey: key,
    queryFn: () => fetchRecipes(supabase, archived, category),
    refetchInterval: (query) => (query.state.data?.recipes.some((r) => r.progress === 'processing') ? POLL_MS : false),
  })
  const error = listed.error ? errorMessage(listed.error) : ''

  // A moved Recipe leaves this view when it goes into or out of the archive. The lists not on
  // screen are dropped, so the other view loads afresh rather than showing it where it was.
  const moved = useCallback(
    (recipe: ListedRecipe) => {
      queryClient.setQueryData<List>(key, (current) => {
        if (!current) return current
        const stays = (recipe.state === 'archived') === archived
        const recipes = stays
          ? current.recipes.map((r) => (r.id === recipe.id ? recipe : r))
          : current.recipes.filter((r) => r.id !== recipe.id)
        const count = stays ? current.archived : current.archived + (archived ? -1 : 1)
        return { recipes, archived: count }
      })
      queryClient.removeQueries({ queryKey: queryKeys.recipes, type: 'inactive' })
      // Unpublishing or republishing changes the Reader's home page.
      void queryClient.invalidateQueries({ queryKey: queryKeys.recipeCards })
    },
    [queryClient, key, archived],
  )

  return (
    <RecipeListView
      isAdmin={isAdmin}
      category={category === undefined ? undefined : (categoryName ?? '…')}
      archived={archived}
      list={listed.data}
      error={error}
      onToggleArchived={() => setArchived((a) => !a)}
      move={(id, move, choice) => moveRecipe(supabase, id, move, choice)}
      onMoved={moved}
    />
  )
}

export type RecipeListViewProps = {
  /** The Admin's list: everyone's Recipes, with Bylines, and Release on a locked one. */
  isAdmin?: boolean
  /** Only one Category's Recipes: its name. */
  category?: string
  /** Showing the archived Recipes rather than the others. */
  archived: boolean
  /** undefined while loading. */
  list?: List
  error?: string
  onToggleArchived: () => void
  /** Moves a Recipe (unpublish, republish, archive, unarchive) and answers with it as it now is.
   * Throws ChoiceNeeded when a republish must choose between pending changes and the live copy. */
  move: (id: ListedRecipe['id'], move: Move, choice?: RepublishChoice) => Promise<ListedRecipe>
  onMoved: (recipe: ListedRecipe) => void
}

/** Every Recipe with its state, a "Pending changes" mark and where its Publishing flow stands,
 * with the moves each state allows. */
export function RecipeListView({
  isAdmin = false,
  category,
  archived,
  list,
  error = '',
  onToggleArchived,
  move,
  onMoved,
}: RecipeListViewProps) {
  return (
    <section aria-label="Recipes" className="space-y-3">
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="text-lg font-semibold">
          {archived ? 'Archived Recipes' : 'Recipes'}
          {category !== undefined && ` in ${category}`}
        </h2>
        <button
          type="button"
          className={secondaryButtonClass}
          aria-pressed={archived}
          onClick={onToggleArchived}
        >
          {archived ? 'Show Recipes' : `Archived${list ? ` (${list.archived})` : ''}`}
        </button>
      </div>
      {category !== undefined && (
        <p className="text-sm">
          <Link className="underline" to="/kitchen">
            Show all Recipes
          </Link>
        </p>
      )}
      <ErrorText error={error} />
      {!list && !error && <p className="text-muted">Loading…</p>}
      {list && list.recipes.length === 0 && (
        <p className="text-muted">{archived ? 'No archived Recipes.' : 'No Recipes yet.'}</p>
      )}
      {list && list.recipes.length > 0 && (
        <ul className="divide-y divide-line border-y border-line">
          {list.recipes.map((recipe) => (
            <Row key={recipe.id} isAdmin={isAdmin} move={move} recipe={recipe} onMoved={onMoved} />
          ))}
        </ul>
      )}
    </section>
  )
}

const ACTIONS: Record<ListedRecipe['state'], { move: Move; label: string }[]> = {
  draft: [{ move: 'archive', label: 'Archive' }],
  published: [{ move: 'unpublish', label: 'Unpublish' }],
  unpublished: [
    { move: 'republish', label: 'Republish' },
    { move: 'archive', label: 'Archive' },
  ],
  archived: [{ move: 'unarchive', label: 'Unarchive' }],
}

const BADGE: Record<ListedRecipe['state'], string> = {
  draft: 'bg-seg text-ink',
  published: 'bg-accent-soft text-accent',
  unpublished: 'bg-tip text-tip-ink',
  archived: 'bg-line-strong text-muted',
}

// Spec §17: a locked Recipe can't be republished by its Author; the Admin can release it.
function actions(recipe: ListedRecipe, isAdmin: boolean): { move: Move; label: string }[] {
  const allowed = ACTIONS[recipe.state].filter(({ move }) => isAdmin || !recipe.locked || move !== 'republish')
  return isAdmin && recipe.locked ? [...allowed, { move: 'release', label: 'Release' }] : allowed
}

function Row({
  isAdmin,
  move: moveTo,
  recipe,
  onMoved,
}: {
  isAdmin: boolean
  move: RecipeListViewProps['move']
  recipe: ListedRecipe
  onMoved: (recipe: ListedRecipe) => void
}) {
  // Republishing a Recipe with pending changes asks which to publish.
  const [choosing, setChoosing] = useState(false)
  const moving = useAction<ListedRecipe, { move: Move; choice?: RepublishChoice }>({
    mutationFn: ({ move, choice }) => moveTo(recipe.id, move, choice),
    onSuccess: (moved) => {
      onMoved(moved)
      setChoosing(false)
    },
    onError: (err) => {
      if (err instanceof ChoiceNeeded) setChoosing(true)
    },
  })
  const busy = moving.isPending ? moving.variables.move : ''
  // ChoiceNeeded isn't an error: the Republish choice shows instead.
  const error = moving.error && !(moving.error instanceof ChoiceNeeded) ? errorMessage(moving.error) : ''

  function run(move: Move, choice?: RepublishChoice) {
    if (move === 'unpublish' && !window.confirm(`Unpublish “${recipe.title}”? Readers can’t open it until you republish it.`)) {
      return
    }
    if (move === 'republish' && !choice && recipe.pending_changes) {
      setChoosing(true)
      return
    }
    moving.mutate({ move, choice })
  }

  const progress = recipe.progress && PROGRESS_TEXT[recipe.progress]
  return (
    <li className="space-y-2 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <Link className="font-medium underline" to={`/kitchen/recipes/${recipe.id}`}>
            {recipe.title}
          </Link>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className={`rounded px-2 py-0.5 ${BADGE[recipe.state]}`} data-testid="state">
              {STATE_TEXT[recipe.state]}
            </span>
            {recipe.pending_changes && (
              <span className="rounded bg-tip px-2 py-0.5 text-tip-ink ring-1 ring-hl">
                Pending changes
              </span>
            )}
            {recipe.locked && <span className="rounded bg-tip px-2 py-0.5 text-warn">Locked by the Admin</span>}
            {!isAdmin && recipe.admin_changed && <span className="text-muted">Changed by the Admin</span>}
            {isAdmin && recipe.byline && <span className="text-muted">By {recipe.byline}</span>}
            {progress && (
              <span
                className={recipe.progress === 'needs_attention' ? 'text-warn' : 'text-muted'}
                data-testid="progress"
              >
                {progress}
              </span>
            )}
          </div>
        </div>
        <div className="flex gap-3">
          {actions(recipe, isAdmin).map(({ move, label }) => (
            <button
              key={move}
              type="button"
              className={secondaryButtonClass}
              disabled={busy !== ''}
              onClick={() => run(move)}
            >
              {busy === move ? `${label}…` : label}
            </button>
          ))}
        </div>
      </div>
      {choosing && (
        <div role="group" aria-label="Republish" className="space-y-2 rounded-2xl bg-tip text-tip-ink p-3 text-sm">
          <p className="font-semibold">This Recipe has pending changes.</p>
          <p>Publish them, or republish what was last live and keep the changes pending?</p>
          <div className="space-y-2">
            <button
              type="button"
              className={cardButtonClass}
              disabled={busy !== ''}
              onClick={() => run('republish', 'changes')}
            >
              Publish the changes
            </button>
            <button
              type="button"
              className={cardSecondaryButtonClass}
              disabled={busy !== ''}
              onClick={() => run('republish', 'live')}
            >
              Republish what was last live
            </button>
            <button type="button" className={cardSecondaryButtonClass} onClick={() => setChoosing(false)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      <ErrorText error={error} />
    </li>
  )
}
