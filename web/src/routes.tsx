import type { RouteObject } from 'react-router'
import { HelloPage } from './HelloPage'
import { NotFound } from './NotFound'

// Paths are relative to the router basename, BASE_PATH ('/recipes').
export const routes: RouteObject[] = [
  { path: '/', element: <HelloPage /> },
  { path: '*', element: <NotFound /> },
]
