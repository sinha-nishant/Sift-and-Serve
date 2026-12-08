import { Link, useNavigate } from 'react-router'
import { RecipeList } from './RecipeList'
import { StorageUsed } from './StorageUsed'
import { buttonClass, secondaryButtonClass } from '../buttons'
import { AdminFrame, ErrorText } from './ui'
import { useAuthor } from './useAuthor'

// `/recipes/admin` (spec §10): only the Author, signed in with password and TOTP. Anyone else
// goes to the sign-in page. The recipe list shows every Recipe and its state (RecipeList).
export function AdminPage() {
  const navigate = useNavigate()
  const author = useAuthor()

  const signOut = async () => {
    if (author.kind === 'signed-in' || author.kind === 'refused') {
      await author.supabase.auth.signOut()
    }
    navigate('/admin/login', { replace: true })
  }

  const signOutButton = (
    <button className={buttonClass} onClick={() => void signOut()}>
      Sign out
    </button>
  )

  return (
    <AdminFrame title="Admin" wide>
      {author.kind === 'loading' && <p className="text-stone-600">Loading…</p>}
      {author.kind === 'signed-in' && (
        <>
          <p>Signed in as {author.email ?? 'the Author'}.</p>
          <p className="flex flex-wrap gap-3">
            <Link className={buttonClass} to="/admin/new">
              New recipe
            </Link>
            <Link className={secondaryButtonClass} to="/admin/categories">
              Categories
            </Link>
          </p>
          <RecipeList supabase={author.supabase} />
          <StorageUsed supabase={author.supabase} />
          {signOutButton}
        </>
      )}
      {author.kind === 'refused' && (
        <>
          <ErrorText error={author.detail} />
          {signOutButton}
        </>
      )}
      {author.kind === 'error' && <ErrorText error={author.message} />}
    </AdminFrame>
  )
}
