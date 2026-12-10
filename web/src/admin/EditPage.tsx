import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { editRecipeAt } from './drafts'
import { errorMessage } from './signIn'
import { AdminFrame, ErrorText } from './ui'
import { useAuthor, type AuthorStatus } from './useAuthor'

// `/recipes/kitchen/edit/<slug>`: where the recipe page's "Edit" leads. The live Recipe is copied
// into pending changes (or the ones already there are kept), then Review opens on them.
export function EditPage() {
  const { slug = '' } = useParams()
  const author = useAuthor()
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const supabase = author.kind === 'signed-in' ? author.supabase : undefined

  useEffect(() => {
    if (!supabase) return
    let cancelled = false
    editRecipeAt(supabase, slug).then(
      (id) => {
        if (!cancelled) navigate(`/kitchen/recipes/${id}`, { replace: true })
      },
      (err: unknown) => {
        if (!cancelled) setError(errorMessage(err))
      },
    )
    return () => {
      cancelled = true
    }
  }, [supabase, slug, navigate])

  return <EditView author={author} error={error} />
}

/** Opening a live Recipe for editing: "Opening…" until Review opens, or what went wrong. */
export function EditView({ author, error = '' }: { author: AuthorStatus; error?: string }) {
  return (
    <AdminFrame title="Edit recipe" nav admin={author.kind === 'signed-in' && author.isAdmin === true}>
      {author.kind === 'refused' && <ErrorText error={author.detail} />}
      {author.kind === 'error' && <ErrorText error={author.message} />}
      {error && <ErrorText error={error} />}
      {!error && (author.kind === 'loading' || author.kind === 'signed-in') && (
        <p className="text-muted">Opening…</p>
      )}
    </AdminFrame>
  )
}
