import type { SupabaseClient } from '@supabase/supabase-js'
import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router'
import { pasteLength, processRecipe } from './drafts'
import { errorMessage } from './signIn'
import { buttonClass } from '../buttons'
import { AdminFrame, ErrorText } from './ui'
import { useAuthor, type AuthorStatus } from './useAuthor'

// `/recipes/kitchen/new` (spec §6): the Paste step. "Process my recipe" starts Processing on the
// server and opens the new draft's own page, which follows its progress. The AI processes; the
// Author reviews.
export function NewRecipePage() {
  const navigate = useNavigate()
  const author = useAuthor()
  const [text, setText] = useState('')
  // Still busy once Processing has started: the draft's own page opens.
  const processing = useMutation({
    mutationFn: (paste: { supabase: SupabaseClient; text: string }) => processRecipe(paste.supabase, paste.text),
    onSuccess: (id) => navigate(`/kitchen/recipes/${id}`),
  })
  const busy = processing.isPending || processing.isSuccess
  const error = processing.error ? errorMessage(processing.error) : ''

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (author.kind !== 'signed-in') return
    processing.mutate({ supabase: author.supabase, text })
  }

  return (
    <NewRecipeView
      author={author}
      text={text}
      busy={busy}
      error={error}
      onTextChange={setText}
      onSubmit={submit}
    />
  )
}

export type NewRecipeViewProps = {
  author: AuthorStatus
  /** The pasted recipe. */
  text: string
  /** Processing is starting. */
  busy: boolean
  error: string
  onTextChange: (text: string) => void
  onSubmit: (event: FormEvent) => void
}

/** The Paste step: the Author pastes a recipe as written and starts Processing. */
export function NewRecipeView({ author, text, busy, error, onTextChange, onSubmit }: NewRecipeViewProps) {
  const length = pasteLength(text)
  return (
    <AdminFrame title="Add a Recipe" wide nav>
      {author.kind === 'loading' && <p className="text-muted">Loading…</p>}
      {author.kind === 'refused' && <ErrorText error={author.detail} />}
      {author.kind === 'error' && <ErrorText error={author.message} />}
      {author.kind === 'signed-in' && (
        <form className="space-y-4" onSubmit={onSubmit}>
          <label className="block">
            Paste the recipe as you'd write it: ingredients, steps, notes, all of it.
            <textarea
              className="mt-2 block w-full rounded-field border border-line-strong bg-card p-3 font-mono text-sm"
              name="recipe"
              rows={18}
              required
              value={text}
              onChange={(event) => onTextChange(event.target.value)}
            />
          </label>
          {length.hint && (
            <p className={length.tooLong ? 'text-sm text-warn' : 'text-sm text-muted'} role="status">
              {length.hint}
            </p>
          )}
          <div className="flex items-center gap-3">
            <button className={buttonClass} type="submit" disabled={busy || !text.trim() || length.tooLong}>
              Process my recipe
            </button>
            <span className="text-sm text-muted">
              Takes about a minute. You can leave this page: the draft is saved as it goes.
            </span>
          </div>
          <ErrorText error={error} />
        </form>
      )}
    </AdminFrame>
  )
}
