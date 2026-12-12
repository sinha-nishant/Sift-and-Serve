import type { ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import { ChatSwitch } from './ChatSwitch'
import { ProcessingAllowance } from './ProcessingAllowance'
import { RecipeList } from './RecipeList'
import { StorageUsed } from './StorageUsed'
import { buttonClass, secondaryButtonClass } from '../buttons'
import { AdminFrame, ErrorText } from './ui'
import { useAuthor, type AuthorStatus } from './useAuthor'

// `/recipes/kitchen` (spec §10): only the Author, signed in with password and TOTP. Anyone else
// goes to the sign-in page. The recipe list shows every Recipe and its state (RecipeList).
export function AdminPage() {
  const navigate = useNavigate()
  const author = useAuthor()

  const signOut = async () => {
    if (author.kind === 'signed-in' || author.kind === 'refused') {
      await author.supabase.auth.signOut()
    }
    navigate('/kitchen/login', { replace: true })
  }

  const supabase = author.kind === 'signed-in' ? author.supabase : undefined
  return (
    <AdminView
      author={author}
      recipeList={supabase && <RecipeList supabase={supabase} isAdmin={author.kind === 'signed-in' && author.isAdmin} />}
      allowance={supabase && <ProcessingAllowance supabase={supabase} />}
      storage={supabase && author.kind === 'signed-in' && author.isAdmin && <StorageUsed supabase={supabase} />}
      chat={supabase && author.kind === 'signed-in' && author.isAdmin && <ChatSwitch supabase={supabase} />}
      onSignOut={() => void signOut()}
    />
  )
}

export type AdminViewProps = {
  author: AuthorStatus
  /** The recipe list (RecipeList, or RecipeListView with sample Recipes). */
  recipeList?: ReactNode
  /** Processing runs this month (ProcessingAllowance, or ProcessingAllowanceView). */
  allowance?: ReactNode
  /** Storage used (StorageUsed, or StorageUsedView). */
  storage?: ReactNode
  /** The Admin's Recipe chat switch (ChatSwitch, or ChatSwitchView). */
  chat?: ReactNode
  onSignOut: () => void
}

/** The Kitchen home: who is signed in, the Admin's Categories and Authors, every Recipe, Storage
 * used, the Admin's Recipe chat switch. Add a Recipe and Sign out are in the header; a refused sign-in, whose header can't show
 * them, gets its own Sign out. */
export function AdminView({ author, recipeList, allowance, storage, chat, onSignOut }: AdminViewProps) {
  const signOutButton = (
    <button className={buttonClass} onClick={onSignOut}>
      Sign out
    </button>
  )

  return (
    <AdminFrame title="Kitchen" wide nav>
      {author.kind === 'loading' && <p className="text-muted">Loading…</p>}
      {author.kind === 'signed-in' && (
        <>
          <p>Signed in as {author.byline || author.email || 'the Author'}.</p>
          {/* Categories and Authors are the Admin's to look after. */}
          {author.isAdmin === true && (
            <p className="flex flex-wrap gap-3">
              <Link className={secondaryButtonClass} to="/kitchen/categories">
                Categories
              </Link>
              <Link className={secondaryButtonClass} to="/kitchen/authors">
                Authors
              </Link>
            </p>
          )}
          {allowance}
          {recipeList}
          {storage}
          {chat}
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
