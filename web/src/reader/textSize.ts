import { useSyncExternalStore } from 'react'

// The Reader's text size for Ingredients and the Method on a phone: Small (the default), Medium
// or Large. Remembered in this browser for every recipe; the server renders Small.
export type TextSize = 0 | 1 | 2

const KEY = 'recipes.textSize'
const listeners = new Set<() => void>()
// What was chosen on this page, which holds even when storage is blocked.
let current: TextSize | undefined

function read(): TextSize {
  try {
    const saved = Number(globalThis.localStorage?.getItem(KEY))
    return saved === 1 || saved === 2 ? saved : 0
  } catch {
    return 0
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  globalThis.addEventListener?.('storage', listener)
  return () => {
    listeners.delete(listener)
    globalThis.removeEventListener?.('storage', listener)
  }
}

export function chooseTextSize(size: TextSize) {
  try {
    globalThis.localStorage?.setItem(KEY, String(size))
  } catch {
    // Storage blocked (private mode, say): the size still changes for this page.
  }
  current = size
  listeners.forEach((listener) => listener())
}

export function useTextSize(): TextSize {
  return useSyncExternalStore(subscribe, () => current ?? read(), () => 0)
}
