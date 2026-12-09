// The screens rendered to static HTML by build.mjs: each is [file, route, title, element].
// They reuse the design-sync previews, so they show the same sample data the previews do.
import type { ReactElement } from 'react'
import * as Home from '../.design-sync/previews/HomeView'
import * as Recipe from '../.design-sync/previews/RecipeView'
import * as Demo from '../.design-sync/previews/DemoView'
import * as DemoForm from '../.design-sync/previews/DemoFormView'
import * as NotFound from '../.design-sync/previews/NotFound'
import * as Login from '../.design-sync/previews/AdminLoginView'
import * as Reset from '../.design-sync/previews/ResetPasswordView'
import * as Admin from '../.design-sync/previews/AdminView'
import * as NewRecipe from '../.design-sync/previews/NewRecipeView'
import * as Edit from '../.design-sync/previews/EditView'
import * as Categories from '../.design-sync/previews/CategoriesView'
import * as Steps from '../.design-sync/previews/DraftStepsView'
import * as Milestones from '../.design-sync/previews/MilestonesView'
import * as Milestone from '../.design-sync/previews/MilestoneView'
import { DraftView, DemoView } from '../.design-sync/entry'

const author = { kind: 'signed-in', email: 'author@example.com' } as const
const demo = (body: ReactElement) => (
  <DemoView config={{ kind: 'loaded', config: { available: true, siteKey: 'sample', used: 1, limit: 5 } }}>{body}</DemoView>
)
const draft = (body: ReactElement) => <DraftView author={author}>{body}</DraftView>

export const screens: [string, string, string, ReactElement][] = [
  ['reader-home', '/', 'Home: all recipes', <Home.AllRecipes />],
  ['reader-home-category', '/?category=Breads&sort=az', 'Home: one Category, A to Z', <Home.OneCategory />],
  ['reader-recipe', '/fudgy-brownies', 'Recipe', <Recipe.Recipe />],
  ['reader-recipe-missing', '/no-such-recipe', 'Recipe not found', <Recipe.Missing />],
  ['reader-demo', '/demo', 'Demo: try the recipe editor', <Demo.Available />],
  ['reader-demo-ready', '/demo', 'Demo form, recipe pasted', demo(<DemoForm.Ready />)],
  ['reader-demo-used-up', '/demo', 'Demo form, runs used up', demo(<DemoForm.UsedUp />)],
  ['page-not-found', '/nowhere/at/all', 'Page not found', <NotFound.PageNotFound />],
  ['admin-login', '/admin/login', 'Sign in: email and password', <Login.Password />],
  ['admin-login-code', '/admin/login', 'Sign in: authenticator code', <Login.Code />],
  ['admin-login-forgot', '/admin/login', 'Sign in: forgot password', <Login.Forgot />],
  ['admin-reset-password', '/admin/reset-password', 'Reset password: new password', <Reset.NewPassword />],
  ['admin-home', '/admin', 'Admin: recipe list', <Admin.SignedIn />],
  ['admin-new', '/admin/new', 'New recipe: paste text', <NewRecipe.Pasted />],
  ['admin-draft-processing', '/admin/recipes/11', 'Draft: processing', draft(<Steps.Processing />)],
  ['admin-draft-review', '/admin/recipes/11', 'Draft: review and edit', draft(<Steps.Reviewing />)],
  ['admin-draft-pending', '/admin/recipes/11', 'Published recipe with pending changes', draft(<Steps.PendingChanges />)],
  ['admin-edit', '/admin/edit/pao-de-queijo', 'Edit a published recipe (opening)', <Edit.Opening />],
  ['admin-categories', '/admin/categories', 'Categories', <Categories.Categories />],
  ['admin-milestones', '/admin/recipes/11/milestones', 'Milestones', <Milestones.Milestones />],
  ['admin-milestone', '/admin/recipes/11/milestones/3', 'One Milestone', <Milestone.Milestone />],
]
