import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { fetchCategories, MAX_NAME_CHARACTERS, renameCategory, type Category } from './categories'
import { errorMessage } from './signIn'
import { buttonClass, secondaryButtonClass } from '../buttons'
import { AdminFrame, ErrorText } from './ui'
import { inputClass } from '../surfaces'
import { useAuthor, type AuthorStatus } from './useAuthor'

// `/recipes/kitchen/categories` (spec §10): every Category, where the Author renames one. None is
// ever deleted. Recipes and Milestones hold a Category by id, so the new name shows everywhere.
// A Category that Processing proposes joins this list only when its Recipe is published.
export function CategoriesPage() {
  const author = useAuthor()
  const supabase = author.kind === 'signed-in' && author.isAdmin ? author.supabase : undefined
  const [categories, setCategories] = useState<Category[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!supabase) return
    let cancelled = false
    fetchCategories(supabase).then(
      (listed) => !cancelled && setCategories(listed),
      (err: unknown) => !cancelled && setError(errorMessage(err)),
    )
    return () => {
      cancelled = true
    }
  }, [supabase])

  const rename = async (id: number, name: string) => {
    if (!supabase) throw new Error('Sign in again to rename a Category.')
    const category = await renameCategory(supabase, id, name)
    setCategories((list) =>
      (list ?? [])
        .map((c) => (c.id === category.id ? category : c))
        .sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()) || a.id - b.id),
    )
    return category
  }

  return <CategoriesView author={author} categories={categories} error={error} rename={rename} />
}

export type CategoriesViewProps = {
  author: AuthorStatus
  /** null while loading. */
  categories: Category[] | null
  error?: string
  /** Renames a Category and answers with it as saved. */
  rename: (id: number, name: string) => Promise<Category>
}

/** Every Category with its Recipes, where the Author renames one. */
export function CategoriesView({ author, categories, error = '', rename }: CategoriesViewProps) {
  return (
    <AdminFrame title="Categories" wide nav admin={author.kind === 'signed-in' && author.isAdmin === true}>
      <p>
        <Link className="text-sm underline" to="/kitchen">
          Kitchen
        </Link>
      </p>
      {author.kind === 'loading' && <p className="text-muted">Loading…</p>}
      {author.kind === 'refused' && <ErrorText error={author.detail} />}
      {author.kind === 'error' && <ErrorText error={author.message} />}
      {/* Only the Admin looks after Categories; any other Author is told so. */}
      {author.kind === 'signed-in' && author.isAdmin === false && <ErrorText error="Only the Admin can do that." />}
      {author.kind === 'signed-in' && author.isAdmin !== false && (
        <CategoryList categories={categories} error={error} rename={rename} canRename />
      )}
    </AdminFrame>
  )
}

function recipesText({ recipes, published }: Category): string {
  if (recipes === 0) return 'No recipes yet'
  return `${recipes} ${recipes === 1 ? 'recipe' : 'recipes'}, ${published} published`
}

// Each Category's name opens the Kitchen's recipe list with just its Recipes. Only the Admin
// renames one (spec §17).
function CategoryList({
  categories,
  error,
  rename,
  canRename,
}: Omit<CategoriesViewProps, 'author'> & { error: string; canRename: boolean }) {
  const [editing, setEditing] = useState<number | null>(null)
  const [saved, setSaved] = useState('')

  if (error) return <ErrorText error={error} />
  if (categories === null) return <p className="text-muted">Loading…</p>
  if (categories.length === 0) {
    return (
      <p className="text-muted">
        No Categories yet. One joins the list when a Recipe in it is published.
      </p>
    )
  }

  const renamed = (category: Category) => {
    setEditing(null)
    setSaved(`Renamed to “${category.name}”. It shows everywhere, including Milestones.`)
  }

  return (
    <>
      <p className="text-sm text-muted">
        A new Category joins the list when the Recipe that proposed it is published.
      </p>
      <p role="status" className="text-sm text-accent">
        {saved}
      </p>
      <ul className="divide-y divide-line border-y border-line">
        {categories.map((category) => (
          <li key={category.id} className="py-3">
            {editing === category.id ? (
              <RenameForm
                rename={rename}
                category={category}
                onSaved={renamed}
                onCancel={() => setEditing(null)}
              />
            ) : (
              <div className="flex items-center justify-between gap-4">
                <div>
                  <Link className="font-medium underline" to={`/kitchen?category=${category.id}`}>
                    {category.name}
                  </Link>
                  <div className="text-sm text-muted">{recipesText(category)}</div>
                </div>
                {canRename && (
                  <button
                    className={secondaryButtonClass}
                    onClick={() => {
                      setSaved('')
                      setEditing(category.id)
                    }}
                  >
                    Rename
                  </button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
    </>
  )
}

function RenameForm({
  rename,
  category,
  onSaved,
  onCancel,
}: {
  rename: CategoriesViewProps['rename']
  category: Category
  onSaved: (category: Category) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(category.name)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSaved(await rename(category.id, name))
    } catch (err) {
      setError(errorMessage(err))
      setBusy(false)
    }
  }

  return (
    <form className="space-y-2" onSubmit={(event) => void submit(event)}>
      <label className="block">
        <span className="sr-only">New name for {category.name}</span>
        <input
          className={inputClass}
          name="name"
          required
          maxLength={Math.max(MAX_NAME_CHARACTERS, category.name.length)}
          autoFocus
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      <div className="flex items-center gap-3">
        <button className={buttonClass} type="submit" disabled={busy || !name.trim()}>
          Save
        </button>
        <button className={secondaryButtonClass} type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
      <ErrorText error={error} />
    </form>
  )
}
