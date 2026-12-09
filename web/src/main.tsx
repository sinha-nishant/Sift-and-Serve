import { createRoot, hydrateRoot } from 'react-dom/client'
import { createBrowserRouter } from 'react-router'
// Self-hosted fonts (served with the app's own files, so no font request leaves the site).
import '@fontsource-variable/inter'
import '@fontsource-variable/plus-jakarta-sans'
import './index.css'
import { App } from './App'
import { BASE_PATH } from './basePath'
import { readInitialRecipe } from './reader/initialRecipe'
import { routes } from './routes'

const router = createBrowserRouter(routes, { basename: BASE_PATH })
const root = document.getElementById('root')!
// A Recipe's page the server rendered (#82) is hydrated from the page it was rendered from, so
// its first view asks the API for nothing. Every other page, and a recipe page the renderer
// couldn't render, starts empty.
const initialRecipe = readInitialRecipe()

if (initialRecipe && root.hasChildNodes()) {
  hydrateRoot(root, <App router={router} initialRecipe={initialRecipe} />)
} else {
  createRoot(root).render(<App router={router} />)
}
