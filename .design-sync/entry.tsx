// The design-sync entry: what Claude Design builds with. Every screen's view (drawn only from
// its props), the pieces that draw only from props, the button styles, and RecipesRouter.
// Left out: the pages themselves (XPage: they read the URL, fetch from the API and check the
// sign-in, so they render nothing useful without the server), App and main.tsx (they mount
// the whole app), Turnstile (loads Cloudflare's script) and Noindex (a <meta> tag only).

import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'

/** Wraps a screen so its links work outside the app: every view uses react-router's Link.
 * `path` is the URL the screen is shown at (without the /recipes base), e.g. "/" or
 * "/admin". */
export function RecipesRouter({ path = '/', children }: { path?: string; children?: ReactNode }) {
  return <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
}

// Reader
export { HomeView } from '../web/src/reader/HomePage'
export { RecipeView, RecipeNotFound } from '../web/src/reader/RecipePage'
export { NotFound } from '../web/src/NotFound'
export { DemoView, DemoFormView } from '../web/src/demo/DemoPage'

// Admin screens
export { AdminLoginView } from '../web/src/admin/AdminLoginPage'
export { ResetPasswordView } from '../web/src/admin/ResetPasswordPage'
export { AdminView } from '../web/src/admin/AdminPage'
export { NewRecipeView } from '../web/src/admin/NewRecipePage'
export { EditView } from '../web/src/admin/EditPage'
export { CategoriesView } from '../web/src/admin/CategoriesPage'
export { DraftView, DraftStepsView } from '../web/src/admin/DraftPage'
export { MilestonesView, MilestoneView } from '../web/src/admin/MilestonesPage'

// Admin pieces
export { RecipeListView } from '../web/src/admin/RecipeList'
export { StorageUsedView } from '../web/src/admin/StorageUsed'
export { PhotoStepView } from '../web/src/admin/PhotoStep'
export { PendingChanges } from '../web/src/admin/PendingChanges'
export { ScalesStep } from '../web/src/admin/ScalesStep'
export { ReviewView, PublishStep, PublishedStep } from '../web/src/admin/Review'
export { CompareVersions, RevisionSteps } from '../web/src/admin/CompareVersions'
export { default as RefField } from '../web/src/admin/RefField'
export { AdminFrame, ErrorText, CodeField, inputClass } from '../web/src/admin/ui'

// The site's one button style, as Tailwind classes for <button> and <Link>.
export { buttonClass, secondaryButtonClass, cardButtonClass, cardSecondaryButtonClass } from '../web/src/buttons'

// The previews' sample data (recipes, drafts, Categories, Milestones), for designs to fill the
// views with: window.RecipesWeb.samples.CARDS and so on.
export * as samples from './samples'
