import type { RouteObject } from 'react-router'
import { Home } from './Home'
import { NotFound } from './NotFound'
import { RecipePage } from './reader/RecipePage'

// Paths are relative to the router basename, BASE_PATH ('/recipes').
// Admin pages load on demand, so Reader pages never download supabase-js.
export const routes: RouteObject[] = [
  { path: '/', element: <Home /> },
  {
    path: '/admin',
    lazy: async () => ({ Component: (await import('./admin/AdminPage')).AdminPage }),
  },
  {
    path: '/admin/new',
    lazy: async () => ({ Component: (await import('./admin/NewRecipePage')).NewRecipePage }),
  },
  {
    path: '/admin/recipes/:id',
    lazy: async () => ({ Component: (await import('./admin/DraftPage')).DraftPage }),
  },
  {
    path: '/admin/recipes/:id/milestones',
    lazy: async () => ({ Component: (await import('./admin/MilestonesPage')).MilestonesPage }),
  },
  {
    path: '/admin/recipes/:id/milestones/:number',
    lazy: async () => ({ Component: (await import('./admin/MilestonesPage')).MilestonePage }),
  },
  {
    path: '/admin/categories',
    lazy: async () => ({ Component: (await import('./admin/CategoriesPage')).CategoriesPage }),
  },
  {
    path: '/admin/edit/:slug',
    lazy: async () => ({ Component: (await import('./admin/EditPage')).EditPage }),
  },
  {
    path: '/admin/login',
    lazy: async () => ({ Component: (await import('./admin/AdminLoginPage')).AdminLoginPage }),
  },
  {
    path: '/admin/reset-password',
    lazy: async () => ({
      Component: (await import('./admin/ResetPasswordPage')).ResetPasswordPage,
    }),
  },
  {
    path: '/demo',
    lazy: async () => ({ Component: (await import('./demo/DemoPage')).DemoPage }),
  },
  // A published Recipe; a draft or unknown slug shows its own not-found page.
  { path: '/:slug', element: <RecipePage /> },
  { path: '*', element: <NotFound /> },
]
