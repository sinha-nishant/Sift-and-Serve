import type { QueryClient } from '@tanstack/react-query'

// Every TanStack Query key the web app uses, in one place, so a page that changes something
// invalidates or updates exactly what other pages read. Keys name the API's data, not the page
// that shows it: two pages that read the same thing share its cache (and one request).
export const queryKeys = {
  /** Who's signed in (`/kitchen/me`): the Reader pages' header and every Kitchen page. */
  me: ['me'] as const,
  /** Every Category (`/admin/categories`). */
  categories: ['categories'] as const,
  /** The Kitchen's recipe lists: all of them (for invalidation), or one view of them. */
  recipes: ['recipes'] as const,
  recipeList: (archived: boolean, category?: number) => ['recipes', { archived, category: category ?? null }] as const,
  /** The Admin's Authors, Invitations and Waitlist requests. */
  authors: ['authors'] as const,
  /** A Recipe's Versions, and one Version in full. */
  versions: (id: string) => ['versions', id] as const,
  version: (id: string, number: string) => ['versions', id, number] as const,
  /** A Recipe's photo (null when it has none). */
  photo: (id: string) => ['photo', id] as const,
  /** This month's Processing runs against the allowance. */
  allowance: ['allowance'] as const,
  /** Storage used by photos. */
  storageUsed: ['storage-used'] as const,
  /** The Admin's Recipe chat switch. */
  chatSwitch: ['chat-switch'] as const,
  /** The Reader's published Recipe cards and the Showcase Recipe (`/recipes/api/recipes`): the
   * home page, the Demo and the Tour. */
  recipeCards: ['recipe-cards'] as const,
  /** The Demo's settings and the visitor's runs used today, and one Demo run as it goes. */
  demoConfig: ['demo-config'] as const,
  demoRun: (id: string) => ['demo-run', id] as const,
  /** Whether "Ask to join" is open, and its Turnstile site key. */
  joinConfig: ['join-config'] as const,
  /** One published Recipe's page for the Reader's choices, by their query string ('' for
   * Hobbyist 1× with grams, the page the server renders). */
  recipe: (slug: string, choices: string) => ['recipe', slug, choices] as const,
  /** A Recipe chat's page (`chat/page`): all of them for a Recipe, or one view at one set of
   * choices. A turn invalidates them all. */
  chatPages: (slug: string) => ['chat-page', slug] as const,
  chatPage: (slug: string, view: string, choices: string) => ['chat-page', slug, view, choices] as const,
}

// What anyone sees, whoever is signed in: the published Recipes, the Demo (counted per visitor,
// not per account) and "Ask to join". Everything else is the signed-in account's.
const PUBLIC_KEYS: ReadonlySet<unknown> = new Set([
  queryKeys.recipe('', '')[0],
  queryKeys.recipeCards[0],
  queryKeys.demoConfig[0],
  queryKeys.demoRun('')[0],
  queryKeys.joinConfig[0],
])

/** On signing out, everything the account loaded (who it is, the Kitchen's lists, its Recipe
 * chats' pages) leaves the tab's cache, so whoever signs in next never sees it. */
export function forgetAccount(queryClient: QueryClient): void {
  queryClient.removeQueries({ predicate: (query) => !PUBLIC_KEYS.has(query.queryKey[0]) })
}
