import { useEffect, useState, useSyncExternalStore } from 'react'

// Where the chat panel goes (spec-reader-chat §3.1; the canvas's ChatLaptopCorner board): from
// 1024 px up a button in the bottom-right corner opens a floating card above the page, which keeps
// its full width; under 1024 px a peek bar opens a bottom sheet. Read from `matchMedia`; the server
// and browsers without it get the phone layout.

export type ChatLayout = 'corner' | 'sheet'

export const CORNER_QUERY = '(min-width: 1024px)'

/** The corner button and the card sit this far (px) from the window's right and bottom edges, or
 * above the Step timer bar while timers run. */
export const CORNER_GAP = 24

/** The corner button's height (px, `min-h-12`): with CORNER_GAP, the room the page leaves below its
 * footer so the button never covers the footer's end. */
export const CORNER_BUTTON_HEIGHT = 48

function query(): MediaQueryList | undefined {
  if (typeof globalThis.matchMedia !== 'function') return undefined
  return globalThis.matchMedia(CORNER_QUERY)
}

function layoutNow(): ChatLayout {
  return query()?.matches ? 'corner' : 'sheet'
}

function subscribe(changed: () => void): () => void {
  const list = query()
  list?.addEventListener?.('change', changed)
  window.addEventListener('resize', changed)
  return () => {
    list?.removeEventListener?.('change', changed)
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
