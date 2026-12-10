import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BeforeAfter, FADE_MS, LEVEL_MS } from './BeforeAfter'

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const pressed = () => screen.getByRole('button', { pressed: true }).textContent
const after = () => screen.getByTestId('after')
const nextLevel = () => act(() => vi.advanceTimersByTime(LEVEL_MS + FADE_MS))

test('the Level lines come from the recipe page, above the After box', () => {
  render(<BeforeAfter />)

  expect(screen.getByText('Talk me through it, with tips at every step')).toBeInTheDocument()
  expect(screen.getByText('Light supervision')).toBeInTheDocument()
  expect(screen.getByText('I don’t need instructions, I need a stopwatch')).toBeInTheDocument()
})

test('the After box fades out, switches Level and fades back in, round all three', () => {
  render(<BeforeAfter />)

  expect(pressed()).toBe('Beginner')
  act(() => vi.advanceTimersByTime(LEVEL_MS))
  expect(after()).toHaveClass('opacity-0')
  expect(pressed()).toBe('Beginner')
  act(() => vi.advanceTimersByTime(FADE_MS))
  expect(after()).toHaveClass('opacity-100')
  expect(pressed()).toBe('Hobbyist')
  expect(screen.getByText('Melt the butter, then stir in the sugar.').closest('ol')).not.toHaveAttribute('aria-hidden', 'true')
  nextLevel()
  expect(pressed()).toBe('Expert')
  nextLevel()
  expect(pressed()).toBe('Beginner')
})

test('picking a Level stays on it, fully shown', () => {
  render(<BeforeAfter />)

  act(() => vi.advanceTimersByTime(LEVEL_MS))
  fireEvent.click(screen.getByRole('button', { name: 'Expert' }))
  act(() => vi.advanceTimersByTime((LEVEL_MS + FADE_MS) * 3))

  expect(pressed()).toBe('Expert')
  expect(after()).toHaveClass('opacity-100')
})

test('with less motion asked for, it stays on Beginner', () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('reduce') }))
  render(<BeforeAfter />)

  act(() => vi.advanceTimersByTime((LEVEL_MS + FADE_MS) * 2))

  expect(pressed()).toBe('Beginner')
  expect(after()).toHaveClass('opacity-100')
})
