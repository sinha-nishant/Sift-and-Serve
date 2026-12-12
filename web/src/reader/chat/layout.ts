import { useEffect, useState, useSyncExternalStore } from 'react'

// Where the chat panel goes (spec-reader-chat §3.1): docked on the right above 1180 px (the page
// narrows beside it), overlaying the page from 1024 to 1180 px, and a peek bar with a bottom sheet
// under 1024 px. Read from `matchMedia`; the server and browsers without it get the phone layout.

export type ChatLayout = 'docked' | 'overlay' | 'sheet'

export const DOCKED_QUERY = '(min-width: 1181px)'
export const OVERLAY_QUERY = '(min-width: 1024px)'

function queries(): MediaQueryList[] {
  if (typeof globalThis.matchMedia !== 'function') return []
  return [globalThis.matchMedia(DOCKED_QUERY), globalThis.matchMedia(OVERLAY_QUERY)]
}

function layoutNow(): ChatLayout {
  const [docked, overlay] = queries()
  if (docked?.matches) return 'docked'
  if (overlay?.matches) return 'overlay'
  return 'sheet'
}

function subscribe(changed: () => void): () => void {
  const lists = queries()
  for (const list of lists) list.addEventListener?.('change', changed)
  window.addEventListener('resize', changed)
  return () => {
    for (const list of lists) list.removeEventListener?.('change', changed)
    window.removeEventListener('resize', changed)
  }
}

export function useChatLayout(): ChatLayout {
  return useSyncExternalStore(subscribe, layoutNow, () => 'sheet')
}

/** The Step timer bar's height (`Timers.tsx`, fixed at the bottom while a timer runs), so the
 * panel, the sheet and the peek bar stop above it and a running timer stays in sight. */
export function useTimerBarHeight(): number {
  const [height, setHeight] = useState(0)
  useEffect(() => {
    let watched: HTMLElement | null = null
    const resize = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(() => measure())
    function measure() {
      const bar = document.querySelector<HTMLElement>('[role="region"][aria-label="Timers"]')
      if (bar !== watched) {
        if (watched) resize?.unobserve(watched)
        if (bar) resize?.observe(bar)
        watched = bar
      }
      setHeight(bar?.offsetHeight ?? 0)
    }
    measure()
    // The bar comes and goes with the timers.
    const appear = new MutationObserver(measure)
    appear.observe(document.body, { childList: true, subtree: true })
    return () => {
      appear.disconnect()
      resize?.disconnect()
    }
  }, [])
  return height
}
