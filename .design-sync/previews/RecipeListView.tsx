import { RecipeListView } from 'recipes-web'
import { RECIPE_LIST, noop, resolved } from '../samples'

const move = resolved(RECIPE_LIST.recipes[0])
export const Recipes = () => <RecipeListView archived={false} list={RECIPE_LIST} move={move} onToggleArchived={noop} onMoved={noop} />
export const Empty = () => <RecipeListView archived={false} list={{ recipes: [], archived: 0 }} move={move} onToggleArchived={noop} onMoved={noop} />
export const Loading = () => <RecipeListView archived={false} move={move} onToggleArchived={noop} onMoved={noop} />
/** The Admin's list: everyone's Recipes with their Bylines, and Release on a locked one. */
export const Admin = () => <RecipeListView isAdmin archived={false} list={RECIPE_LIST} move={move} onToggleArchived={noop} onMoved={noop} />
