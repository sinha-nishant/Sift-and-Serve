export type SharePage = 'home' | 'demo' | 'join'

/** Each page's card. The words under the picture (title, description) are the server's. */
export const SHARE_CARDS: Record<SharePage, { headline: string; line: string }> = {
  home: { headline: 'Bake something good today.', line: 'Clear, tested recipes with every step explained.' },
  demo: { headline: 'Your recipe, written for beginners and experts', line: 'Got a recipe only you know how to make? Paste it in.' },
  join: { headline: 'Publish your own Recipes', line: 'Authors are invited. Ask to join.' },
}
