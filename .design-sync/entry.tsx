// The design-sync entry: what Claude Design builds with. Every screen's view (drawn only from
// its props), the pieces that draw only from props, the button styles, RecipesRouter and
// DialogFrame.
// Left out: the pages themselves (XPage: they read the URL, fetch from the API and check the
// sign-in, so they render nothing useful without the server), App and main.tsx (they mount
// the whole app), Turnstile (loads Cloudflare's script) and Noindex (a <meta> tag only).

import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { MemoryRouter } from 'react-router'

/** Wraps a screen so its links work outside the app: every view uses react-router's Link.
 * `path` is the URL the screen is shown at (without the /recipes base), e.g. "/" or
 * "/admin". */
export function RecipesRouter({ path = '/', children }: { path?: string; children?: ReactNode }) {
  return <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
}

const PORTAL_ROOT = 'headlessui-portal-root'

/** Shows a Kitchen dialog (`CropDialog`, `PublishDialog`) inside this box instead of over the
 * whole page. Headless UI portals a dialog to <body> and fixes it to the viewport; in here it
 * portals into the box, which also holds its backdrop. `height` is the box's height in px.
 * A Dialog ignores Portal.Group (it forces the root portal): it portals into the element with
 * id "headlessui-portal-root", found once as it mounts. So while this box's children render,
 * the box's own root carries that id, and after each commit it gives the id back. */
export function DialogFrame({ height = 560, children }: { height?: number; children?: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  const own = useRef<HTMLDivElement | null>(null)
  const hidden = useRef<HTMLElement | null>(null)
  const [ready, setReady] = useState(false)
  useLayoutEffect(() => setReady(true), [])
  useLayoutEffect(() => {
    own.current?.removeAttribute('id')
    hidden.current?.setAttribute('id', PORTAL_ROOT)
    hidden.current = null
  })
  if (ready && box.current) {
    if (!own.current) {
      own.current = document.createElement('div')
      own.current.dataset.dialogFrame = ''
    }
    // A Portal removes its root once empty, so put it back.
    if (!own.current.isConnected) box.current.appendChild(own.current)
    const other = document.getElementById(PORTAL_ROOT)
    if (other && other !== own.current) {
      other.removeAttribute('id')
      // Another frame's root (rendered just before this one) needs nothing given back.
      if (!('dialogFrame' in other.dataset)) hidden.current = other
    }
    own.current.id = PORTAL_ROOT
  }
  return (
    <div ref={box} style={{ position: 'relative', height, overflow: 'hidden', transform: 'translateZ(0)' }}>
      {ready && children}
    </div>
  )
}

// Site chrome: every page's header and footer, and their parts. SiteHeaderView is SiteHeader
// with the account passed in (SiteHeader reads the session and adds the tour).
export {
  SiteHeaderView,
  SiteFooter,
  footerLinkClass,
  Logo,
  ThemeToggle,
  Badge,
  AccountMenu,
} from '../web/src/SiteChrome'
export { TourOfferCardView, TourCard, EndButton as TourEndButton } from '../web/src/tour/Tour'
// The picture a link to the home, demo or join page shows in chat apps, Slack and social sites:
// 1200×630, always in the light palette. The site's PNGs are saved from it (npm run share-cards).
export { ShareCard } from '../web/src/share/ShareCard'

// Reader
export { HomeView } from '../web/src/reader/HomePage'
export { RecipeView, RecipeNotFound } from '../web/src/reader/RecipePage'
// Step timers: the pill a wait in a Step's text becomes, and the bar pinned to the bottom of the
// window while timers run. Both read the timers saved in this browser; startTimer adds one.
export { TimerPill, TimerBar } from '../web/src/reader/Timers'
export { startTimer } from '../web/src/reader/timerStore'
export { NotFound } from '../web/src/NotFound'
export { DemoView, DemoFormView } from '../web/src/demo/DemoPage'
export { BeforeAfter } from '../web/src/demo/BeforeAfter'
export { JoinView } from '../web/src/join/JoinPage'

// Admin screens
export { AdminLoginView } from '../web/src/admin/AdminLoginPage'
export { ResetPasswordView } from '../web/src/admin/ResetPasswordPage'
export { AdminView } from '../web/src/admin/AdminPage'
export { NewRecipeView } from '../web/src/admin/NewRecipePage'
export { EditView } from '../web/src/admin/EditPage'
export { CategoriesView } from '../web/src/admin/CategoriesPage'
export { DraftView, DraftStepsView, UnpublishedStep, ArchivedStep } from '../web/src/admin/DraftPage'
export { MilestonesView, MilestoneView } from '../web/src/admin/MilestonesPage'
export { AuthorsView } from '../web/src/admin/AuthorsPage'

// Admin pieces
export { RecipeListView } from '../web/src/admin/RecipeList'
export { StorageUsedView } from '../web/src/admin/StorageUsed'
export { PhotoStepView } from '../web/src/admin/PhotoStep'
export { CropDialog } from '../web/src/admin/CropDialog'
export { PublishDialog } from '../web/src/admin/PublishDialog'
export { ProcessingAllowanceView } from '../web/src/admin/ProcessingAllowance'
export { PendingChanges } from '../web/src/admin/PendingChanges'
export { ScalesStep } from '../web/src/admin/ScalesStep'
export { ReviewView, PublishStep, PublishedStep } from '../web/src/admin/Review'
export { CompareVersions, RevisionSteps } from '../web/src/admin/CompareVersions'
export { default as RefField } from '../web/src/admin/RefField'
export { AdminFrame, ErrorText, CodeField } from '../web/src/admin/ui'

// The shared boxes: a Kitchen panel, a Reader card and a text field, as Tailwind classes.
export { panelClass, readerCardClass, inputClass } from '../web/src/surfaces'

// The site's one button style, as Tailwind classes for <button> and <Link>.
export {
  buttonClass,
  secondaryButtonClass,
  cardButtonClass,
  cardSecondaryButtonClass,
  iconButtonClass,
} from '../web/src/buttons'

// The previews' sample data (recipes, drafts, Categories, Milestones), for designs to fill the
// views with: window.RecipesWeb.samples.CARDS and so on.
export * as samples from './samples'
