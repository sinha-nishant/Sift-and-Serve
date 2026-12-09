import { Navigate, useLocation, type RouteObject } from 'react-router'
import { Home } from './Home'
import { NotFound } from './NotFound'
import { RecipePage } from './reader/RecipePage'

// The Admin area was renamed the Kitchen (spec §17): old links keep working. The server
// redirects them too; this covers navigation inside the web app.
function ToKitchen() {
  const { pathname, search, hash } = useLocation()
  return <Navigate to={{ pathname: pathname.replace(/^\/admin/, '/kitchen'), search, hash }} replace />
}

// Paths are relative to the router basename, BASE_PATH ('/recipes').
// Admin pages load on demand, so Reader pages never download supabase-js.
export const routes: RouteObject[] = [
  { path: '/', element: <Home /> },
  {
    path: '/kitchen',
    lazy: async () => ({ Component: (await import('./admin/AdminPage')).AdminPage }),
  },
  {
    path: '/kitchen/new',
    lazy: async () => ({ Component: (await import('./admin/NewRecipePage')).NewRecipePage }),
  },
  {
    path: '/kitchen/recipes/:id',
    lazy: async () => ({ Component: (await import('./admin/DraftPage')).DraftPage }),
  },
  {
    path: '/kitchen/recipes/:id/milestones',
    lazy: async () => ({ Component: (await import('./admin/MilestonesPage')).MilestonesPage }),
  },
  {
    path: '/kitchen/recipes/:id/milestones/:number',
    lazy: async () => ({ Component: (await import('./admin/MilestonesPage')).MilestonePage }),
  },
  {
    path: '/kitchen/categories',
    lazy: async () => ({ Component: (await import('./admin/CategoriesPage')).CategoriesPage }),
  },
  {
    path: '/kitchen/edit/:slug',
    lazy: async () => ({ Component: (await import('./admin/EditPage')).EditPage }),
  },
  {
    path: '/kitchen/login',
    lazy: async () => ({ Component: (await import('./admin/AdminLoginPage')).AdminLoginPage }),
  },
  {
    path: '/kitchen/reset-password',
    lazy: async () => ({
      Component: (await import('./admin/ResetPasswordPage')).ResetPasswordPage,
    }),
  },
  {
    path: '/kitchen/welcome',
    lazy: async () => ({ Component: (await import('./admin/ResetPasswordPage')).WelcomePage }),
  },
  {
    path: '/kitchen/authors',
    lazy: async () => ({ Component: (await import('./admin/AuthorsPage')).AuthorsPage }),
  },
  { path: '/admin', element: <ToKitchen /> },
  { path: '/admin/*', element: <ToKitchen /> },
  {
    path: '/join',
    lazy: async () => ({ Component: (await import('./join/JoinPage')).JoinPage }),
  },
  {
    path: '/demo',
    lazy: async () => ({ Component: (await import('./demo/DemoPage')).DemoPage }),
  },
  // A published Recipe; a draft or unknown slug shows its own not-found page.
  { path: '/:slug', element: <RecipePage /> },
  { path: '*', element: <NotFound /> },
]
