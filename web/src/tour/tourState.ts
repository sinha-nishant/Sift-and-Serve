import { useSyncExternalStore } from 'react'
import type { Level } from '../reader/recipe'

// The Reader's tour: offered once ever, on the first visit (a flag in localStorage), and while
// it runs, its place is kept in sessionStorage so it carries across the pages it visits.

export const OFFERED_KEY = 'recipes.tour.offered'
const PLACE_KEY = 'recipes.tour.place'

export type TourStep = {
  page: 'demo' | 'recipe'
  /** The Level the recipe page shows at this step. */
  level?: Level
  /** What the step points at. */
  target: string
  title: string
  text: string
}

export const TOUR_STEPS: TourStep[] = [
  {
    page: 'demo',
    target: '[data-tour="demo-summary"]',
    title: 'Start with the test drive',
    text: 'Paste any recipe here. It’s read into a structured recipe, checked for problems, and rewritten for a beginner and an expert.',
  },
  {
    page: 'demo',
    target: '[data-tour="demo-before-after"]',
    title: 'What comes out',
    text: 'On the left, a recipe as you’d paste it. On the right, the recipe it becomes. Next, a finished one.',
  },
  {
    page: 'recipe',
    level: 'hobbyist',
    target: '[aria-label="Expertise level"]',
    title: 'Choose how much help you want',
    text: 'This is a finished Recipe. Hobbyist is the Recipe as its author wrote it. Next, the same Recipe for a beginner.',
  },
  {
    page: 'recipe',
    level: 'beginner',
    target: '[aria-label="Expertise level"]',
    title: 'Beginner talks you through it',
    text: 'Beginner adds tips and what to look for at every step. Amounts, times and temperatures stay the same.',
  },
  {
    page: 'recipe',
    level: 'beginner',
    target: '[aria-label="You’ll need"]',
    title: 'Ingredients sit with their steps',
    text: 'Each step lists the ingredients it uses, with amounts, right above it, so you don’t scroll back up to the list. Tap a step when it’s done to cross it off.',
  },
  {
    page: 'recipe',
    level: 'expert',
    target: '[aria-label="Expertise level"]',
    title: 'Expert keeps it short',
    text: 'Expert is the short version for confident bakers. Switch any time; the link to the page keeps the Level you picked.',
  },
]

/** Where the tour is: its step, and the finished Recipe it shows (the oldest published). */
export type TourPlace = { step: number; slug?: string }

const listeners = new Set<() => void>()
let cached: { raw: string | null; place: TourPlace | null } = { raw: null, place: null }

function read(): TourPlace | null {
  const raw = sessionStorage.getItem(PLACE_KEY)
  if (raw !== cached.raw) {
    let place: TourPlace | null = null
    try {
      place = raw ? (JSON.parse(raw) as TourPlace) : null
    } catch {
      place = null
    }
    cached = { raw, place }
  }
  return cached.place
}

export function setTourPlace(place: TourPlace | null) {
  if (place) sessionStorage.setItem(PLACE_KEY, JSON.stringify(place))
  else sessionStorage.removeItem(PLACE_KEY)
  listeners.forEach((listener) => listener())
}

export function useTourPlace(): TourPlace | null {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    read,
    () => null,
  )
}

/** The steps for this tour: without a published Recipe, only the demo's. */
export function stepsFor(place: TourPlace): TourStep[] {
  return place.slug ? TOUR_STEPS : TOUR_STEPS.filter((step) => step.page === 'demo')
}

/** The address a step is shown at. */
export function stepPath(step: TourStep, slug: string | undefined): { pathname: string; search: string } {
  if (step.page === 'demo' || !slug) return { pathname: '/demo', search: '' }
  return { pathname: `/${slug}`, search: `?level=${step.level ?? 'hobbyist'}` }
}

export function wasOffered(): boolean {
  try {
    return localStorage.getItem(OFFERED_KEY) !== null
  } catch {
    return true
  }
}

export function markOffered() {
  try {
    localStorage.setItem(OFFERED_KEY, new Date().toISOString())
  } catch {
    // Private browsing without storage: it may be offered again; that's all.
  }
}
