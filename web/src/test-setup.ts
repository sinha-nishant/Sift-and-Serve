import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach } from 'vitest'
import { OFFERED_KEY } from './tour/tourState'

afterEach(cleanup)

// The first-visit tour offer stays away unless a test asks for it (tour.test.tsx).
beforeEach(() => {
  if (typeof localStorage !== 'undefined') localStorage.setItem(OFFERED_KEY, 'test')
})

// jsdom has no ResizeObserver; Headless UI's anchored menus watch their button with one.
if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}
