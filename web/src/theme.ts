import { useSyncExternalStore } from 'react'

// Light or dark: a `dark` class on <html> (index.css). index.html sets it before the first paint
// from the Reader's saved choice, else the system's; the header's moon button flips it and saves
// the choice on this browser.

export type Theme = 'light' | 'dark'

export const THEME_KEY = 'theme'

const listeners = new Set<() => void>()

function current(): Theme {
  return document.documentElement.classList.contains('dark') ? 'dark' : 'light'
}

export function setTheme(theme: Theme) {
  document.documentElement.classList.toggle('dark', theme === 'dark')
  try {
    localStorage.setItem(THEME_KEY, theme)
  } catch {
    // Storage blocked (private mode, say): the choice lasts until the page is left.
  }
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** The theme shown; light in the server's HTML, so hydration matches, then the real one. */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, current, () => 'light')
}
