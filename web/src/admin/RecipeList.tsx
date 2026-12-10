import type { SupabaseClient } from '@supabase/supabase-js'
import { useCallback, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { fetchCategories } from './categories'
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

// The Admin recipe list (spec §6, §7): every Recipe with its state, a "Pending changes" mark and
// where its Publishing flow stands. From here the Author unpublishes and republishes published
// Recipes, and archives and unarchives draft or unpublished ones. Archived Recipes are behind
// the "Archived" filter. Nothing is ever deleted. While anything is processing, the list checks
// again every 5 s.
export function RecipeList({ supabase, isAdmin = false }: { supabase: SupabaseClient; isAdmin?: boolean }) {
  const [archived, setArchived] = useState(false)
  const [list, setList] = useState<List>()
  const [error, setError] = useState('')
  const [round, setRound] = useState(0)
  // `?category=<id>`: the Categories page's link to one Category's Recipes.
  const [params] = useSearchParams()
  const categoryParam = Number(params.get('category'))
  const category = Number.isInteger(categoryParam) && categoryParam > 0 ? categoryParam : undefined
  const [categoryName, setCategoryName] = useState<string>()

  useEffect(() => {
    setCategoryName(undefined)
    if (category === undefined) return
    let cancelled = false
    fetchCategories(supabase).then(
      (all) => !cancelled && setCategoryName(all.find((c) => c.id === category)?.name ?? 'this Category'),
      () => !cancelled && setCategoryName('this Category'),
    )
    return () => {
      cancelled = true
    }
  }, [supabase, category])

  const processing = list?.recipes.some((r) => r.progress === 'processing') ?? false

  useEffect(() => {
    let cancelled = false
    fetchRecipes(supabase, archived, category).then(
      (next) => {
        if (cancelled) return
        setList(next)
        setError('')
      },
      (err: unknown) => !cancelled && setError(errorMessage(err)),
    )
    return () => {
      cancelled = true
    }
  }, [supabase, archived, category, round])

  useEffect(() => {
    if (!processing) return
    const timer = setTimeout(() => setRound((n) => n + 1), POLL_MS)
    return () => clearTimeout(timer)
    // `round` too: a check that failed still schedules the next one.
  }, [processing, list, round])

  // A moved Recipe leaves this view when it goes into or out of the archive.
  const moved = useCallback(
    (recipe: ListedRecipe) => {
      setList((current) => {
        if (!current) return current
        const stays = (recipe.state === 'archived') === archived
        const recipes = stays
          ? current.recipes.map((r) => (r.id === recipe.id ? recipe : r))
          : current.recipes.filter((r) => r.id !== recipe.id)
        const count = stays ? current.archived : current.archived + (archived ? -1 : 1)
        return { recipes, archived: count }
      })
    },
    [archived],
  )

  return (
    <RecipeListView
      isAdmin={isAdmin}
      category={category === undefined ? undefined : (categoryName ?? '…')}
      archived={archived}
      list={list}
      error={error}
      onToggleArchived={() => {
        setList(undefined)
        setArchived((a) => !a)
      }}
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
  const [busy, setBusy] = useState<Move | ''>('')
  const [error, setError] = useState('')
  // Republishing a Recipe with pending changes asks which to publish.
  const [choosing, setChoosing] = useState(false)

  async function run(move: Move, choice?: RepublishChoice) {
    if (move === 'unpublish' && !window.confirm(`Unpublish “${recipe.title}”? Readers can’t open it until you republish it.`)) {
      return
    }
    if (move === 'republish' && !choice && recipe.pending_changes) {
      setChoosing(true)
      return
    }
    setBusy(move)
    setError('')
    try {
      onMoved(await moveTo(recipe.id, move, choice))
      setChoosing(false)
    } catch (err) {
      if (err instanceof ChoiceNeeded) setChoosing(true)
      else setError(errorMessage(err))
    } finally {
      setBusy('')
    }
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
              onClick={() => void run(move)}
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
              onClick={() => void run('republish', 'changes')}
            >
              Publish the changes
            </button>
            <button
              type="button"
              className={cardSecondaryButtonClass}
              disabled={busy !== ''}
              onClick={() => void run('republish', 'live')}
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
