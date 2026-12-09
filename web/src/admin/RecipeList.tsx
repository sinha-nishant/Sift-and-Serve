import type { SupabaseClient } from '@supabase/supabase-js'
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router'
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
export function RecipeList({ supabase }: { supabase: SupabaseClient }) {
  const [archived, setArchived] = useState(false)
  const [list, setList] = useState<List>()
  const [error, setError] = useState('')
  const [round, setRound] = useState(0)

  const processing = list?.recipes.some((r) => r.progress === 'processing') ?? false

  useEffect(() => {
    let cancelled = false
    fetchRecipes(supabase, archived).then(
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
  }, [supabase, archived, round])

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
export function RecipeListView({ archived, list, error = '', onToggleArchived, move, onMoved }: RecipeListViewProps) {
  return (
    <section aria-label="Recipes" className="space-y-3">
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="text-lg font-semibold">{archived ? 'Archived recipes' : 'Recipes'}</h2>
        <button
          type="button"
          className={secondaryButtonClass}
          aria-pressed={archived}
          onClick={onToggleArchived}
        >
          {archived ? 'Show recipes' : `Archived${list ? ` (${list.archived})` : ''}`}
        </button>
      </div>
      <ErrorText error={error} />
      {!list && !error && <p className="text-stone-600">Loading…</p>}
      {list && list.recipes.length === 0 && (
        <p className="text-stone-600">{archived ? 'No archived recipes.' : 'No recipes yet.'}</p>
      )}
      {list && list.recipes.length > 0 && (
        <ul className="divide-y divide-stone-200 border-y border-stone-200">
          {list.recipes.map((recipe) => (
            <Row key={recipe.id} move={move} recipe={recipe} onMoved={onMoved} />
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
  draft: 'bg-stone-100 text-stone-700',
  published: 'bg-green-100 text-green-800',
  unpublished: 'bg-amber-100 text-amber-800',
  archived: 'bg-stone-200 text-stone-600',
}

function Row({
  move: moveTo,
  recipe,
  onMoved,
}: {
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
          <Link className="font-medium underline" to={`/admin/recipes/${recipe.id}`}>
            {recipe.title}
          </Link>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className={`rounded px-2 py-0.5 ${BADGE[recipe.state]}`} data-testid="state">
              {STATE_TEXT[recipe.state]}
            </span>
            {recipe.pending_changes && (
              <span className="rounded bg-amber-50 px-2 py-0.5 text-amber-800 ring-1 ring-amber-300">
                Pending changes
              </span>
            )}
            {progress && (
              <span
                className={recipe.progress === 'needs_attention' ? 'text-red-700' : 'text-stone-600'}
                data-testid="progress"
              >
                {progress}
              </span>
            )}
          </div>
        </div>
        <div className="flex gap-3">
          {ACTIONS[recipe.state].map(({ move, label }) => (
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
        <div role="group" aria-label="Republish" className="space-y-2 rounded border border-amber-300 bg-amber-50 p-3 text-sm">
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
