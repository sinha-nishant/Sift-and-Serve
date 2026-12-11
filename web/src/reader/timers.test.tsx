import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { ReaderRecipe } from './recipe'
import { BROWNIES } from './testRecipe'
import {
  addMinute,
  clock,
  extendTimer,
  extraMinutes,
  getTimers,
  isRinging,
  resetTimers,
  startTimer,
  timeLeft,
} from './timerStore'

vi.mock('../admin/supabase', () => ({
  getSupabase: async () => ({ auth: { getSession: async () => ({ data: { session: null } }) } }),
}))

const MINUTE = 60_000

beforeEach(() => {
  localStorage.clear()
  resetTimers()
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function open(recipe: ReaderRecipe) {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json(recipe))))
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes/brownies'] })
  render(<RouterProvider router={router} />)
}

test('tapping a time in a step starts its timer, without crossing the step off', async () => {
  open(BROWNIES)
  const step = await screen.findByRole('article', { name: 'Step 2' })
  // The temperature stays plain bold text; only the wait is a button.
  expect(within(step).queryByRole('button', { name: /350°F/ })).toBeNull()

  fireEvent.click(within(step).getByRole('button', { name: 'Start a 25 minutes timer' }))

  expect(within(step).getByRole('button', { name: 'Mark step 2 done' })).toHaveAttribute('aria-pressed', 'false')
  expect(within(step).getByRole('button', { name: /25 minutes, timer running, 25:00 left/ })).toBeInTheDocument()
  const bar = screen.getByRole('region', { name: 'Timers' })
  expect(within(bar).getByText('Step 2 · 25 minutes')).toBeInTheDocument()
  expect(within(bar).getByText('25:00')).toBeInTheDocument()
  // Kept in this browser, so a reload finds it.
  expect(JSON.parse(localStorage.getItem('recipes-timers') ?? '[]')).toHaveLength(1)

  fireEvent.click(within(bar).getByRole('button', { name: 'Stop the step 2 timer' }))
  expect(screen.queryByRole('region', { name: 'Timers' })).toBeNull()
  expect(within(step).getByRole('button', { name: 'Start a 25 minutes timer' })).toBeInTheDocument()
})

test('a time with no timer from the API stays plain bold text', async () => {
  const method = structuredClone(BROWNIES.method)
  delete method[1].parts[3].timer
  open({ ...BROWNIES, method })
  const step = await screen.findByRole('article', { name: 'Step 2' })
  expect(within(step).queryByRole('button', { name: /25 minutes/ })).toBeNull()
  expect(within(step).getByText('25 minutes').tagName).toBe('STRONG')
})

test('a timer that ends rings in the bar and offers another minute', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  open(BROWNIES)
  const step = await screen.findByRole('article', { name: 'Step 2' })
  fireEvent.click(within(step).getByRole('button', { name: 'Start a 25 minutes timer' }))
  await act(async () => {
    vi.advanceTimersByTime(25 * MINUTE + 1000)
  })
  const bar = screen.getByRole('region', { name: 'Timers' })
  expect(within(bar).getByText('Time’s up')).toBeInTheDocument()
  expect(within(step).getByRole('button', { name: /timer running, now left/ })).toBeInTheDocument()
  fireEvent.click(within(bar).getByRole('button', { name: '1 more minute for step 2' }))
  expect(within(bar).getByText('1:00')).toBeInTheDocument()
})

test('a range rings at its low end, then counts on to its high end', () => {
  vi.useFakeTimers()
  vi.setSystemTime(0)
  startTimer({ id: 'b#hobbyist/4/1', slug: 'b', title: 'B', level: 'hobbyist', step: '4', label: '27–30 minutes', low: 27, high: 30 })
  let [t] = getTimers()
  expect(clock(timeLeft(t, 0))).toBe('27:00')
  expect(isRinging(t, 27 * MINUTE)).toBe(true)
  expect(extraMinutes(t)).toBe(3)

  vi.setSystemTime(27 * MINUTE)
  extendTimer(t.id)
  ;[t] = getTimers()
  expect(isRinging(t, 27 * MINUTE)).toBe(false)
  expect(clock(timeLeft(t, 27 * MINUTE))).toBe('3:00')
  expect(extraMinutes(t)).toBe(0)

  // After it rang, +1 min counts from now.
  vi.setSystemTime(40 * MINUTE)
  addMinute(t.id)
  ;[t] = getTimers()
  expect(clock(timeLeft(t, 40 * MINUTE))).toBe('1:00')
  expect(clock(65 * MINUTE)).toBe('1:05:00')
})

test('the same wait at another Level shows that timer, and other Recipes’ timers link to them', async () => {
  // Started at Beginner (same step and length) and on another Recipe.
  startTimer({ id: 'brownies#beginner/2/3', slug: 'brownies', title: 'Fudgy Brownies', level: 'beginner', step: '2', label: '25 minutes', low: 25, high: 25 })
  startTimer({ id: 'buns#hobbyist/5/1', slug: 'buns', title: 'Sticky Buns', level: 'hobbyist', step: '5', label: '90 minutes', low: 90, high: 90 })
  open(BROWNIES)
  const step = await screen.findByRole('article', { name: 'Step 2' })
  expect(within(step).getByRole('button', { name: /25 minutes, timer running/ })).toBeInTheDocument()
  const bar = screen.getByRole('region', { name: 'Timers' })
  expect(within(bar).getByText('Step 2 · 25 minutes')).toBeInTheDocument()
  expect(within(bar).getByRole('link', { name: 'Sticky Buns' })).toHaveAttribute('href', '/recipes/buns')
})
