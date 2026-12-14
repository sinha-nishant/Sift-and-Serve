import { act, fireEvent, screen, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import { CHAT_BROWNIES } from './chat/testChatPage'
import type { ChatRecipe, ReaderRecipe } from './recipe'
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
  renderWithQuery(<RouterProvider router={router} />)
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

// ---------- Recipe chat (spec-reader-chat §3.6) ----------

// A signed-in person's chat with edits: the page flips "With my changes" (CHAT_BROWNIES: Step 2
// bakes for a changed 30 minutes).
function openChat(page: ChatRecipe = CHAT_BROWNIES) {
  localStorage.setItem('sb-example-auth-token', '{}')
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => {
      const path = url.split('?')[0]!
      if (path.endsWith('/chat/config')) return Promise.resolve(Response.json({ available: false }))
      if (path.endsWith('/chat/page')) return Promise.resolve(Response.json(page))
      if (path.endsWith('/chat'))
        return Promise.resolve(
          Response.json({
            messages: [],
            version: CHAT_BROWNIES.version,
            live_version: CHAT_BROWNIES.live_version,
            state: { level: 'hobbyist', has_edits: true, level_states: CHAT_BROWNIES.level_states, counts: {} },
          }),
        )
      if (path.startsWith('/recipes/api/admin/')) return Promise.resolve(Response.json({}, { status: 404 }))
      return Promise.resolve(Response.json(BROWNIES))
    }),
  )
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes/brownies'] })
  renderWithQuery(<RouterProvider router={router} />)
}

test('“With my changes” keys the Method’s timers with the chat marker, and the Level is still read', async () => {
  openChat()
  const step = await screen.findByRole('article', { name: 'Step 2' })
  fireEvent.click(await within(step).findByRole('button', { name: 'changed: Start a 30 minutes timer' }))
  const [timer] = getTimers()
  expect(timer!.id).toMatch(/^brownies~chat#hobbyist\/2\//)
  expect(timer!.level).toBe('hobbyist')
  expect(timer!.slug).toBe('brownies')
  // The bar still shows it as this Recipe's.
  expect(within(screen.getByRole('region', { name: 'Timers' })).getByText('Step 2 · 30 minutes')).toBeInTheDocument()
})

test('a running Original timer never shows on a changed pill, even of the same length', async () => {
  startTimer({ id: 'brownies#hobbyist/2/3', slug: 'brownies', title: 'Fudgy Brownies', level: 'hobbyist', step: '2', label: '30 minutes', low: 30, high: 30 })
  openChat()
  const step = await screen.findByRole('article', { name: 'Step 2' })
  expect(await within(step).findByRole('button', { name: 'changed: Start a 30 minutes timer' })).toBeInTheDocument()
  expect(within(step).queryByRole('button', { name: /timer running/ })).toBeNull()
})

test('a changed pill keeps its timer when a later edit moves the wait to another Part of the Step', async () => {
  // Started when the wait was the Step's first Part; an edit since put text before it.
  startTimer({ id: 'brownies~chat#hobbyist/2/1', slug: 'brownies', title: 'Fudgy Brownies', level: 'hobbyist', step: '2', label: '30 minutes', low: 30, high: 30 })
  openChat()
  const step = await screen.findByRole('article', { name: 'Step 2' })
  expect(await within(step).findByRole('button', { name: /^changed: 30 minutes, timer running/ })).toBeInTheDocument()
})

test('an unchanged wait under “With my changes” still shows the Original’s timer (same Step and length)', async () => {
  const unchanged = structuredClone(CHAT_BROWNIES)
  delete unchanged.method[1]!.parts[3]!.changed
  startTimer({ id: 'brownies#hobbyist/2/3', slug: 'brownies', title: 'Fudgy Brownies', level: 'hobbyist', step: '2', label: '30 minutes', low: 30, high: 30 })
  openChat(unchanged)
  const step = await screen.findByRole('article', { name: 'Step 2' })
  expect(await within(step).findByRole('button', { name: /30 minutes, timer running/ })).toBeInTheDocument()
})
