import { AdminView, RecipeListView, StorageUsedView } from 'recipes-web'
import { RECIPE_LIST, noop, resolved } from '../samples'

export const SignedIn = () => (
  <AdminView
    author={{ kind: 'signed-in', email: 'author@example.com' } as const}
    recipeList={
      <RecipeListView archived={false} list={RECIPE_LIST} move={resolved(RECIPE_LIST.recipes[0])} onToggleArchived={noop} onMoved={noop} />
    }
    storage={<StorageUsedView used={{ used_bytes: 312_000_000, limit_bytes: 1_000_000_000, warn: false }} />}
    onSignOut={noop}
  />
)
export const Refused = () => (
  <AdminView author={{ kind: 'refused', detail: 'Only the Author can use the Admin area.' }} onSignOut={noop} />
)
export const Loading = () => <AdminView author={{ kind: 'loading' }} onSignOut={noop} />
