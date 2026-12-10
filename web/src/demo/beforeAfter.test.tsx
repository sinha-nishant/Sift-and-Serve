import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BeforeAfter, LEVEL_MS } from './BeforeAfter'

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const pressed = () => screen.getByRole('button', { pressed: true }).textContent

test('the After side plays through the Levels, saying what each is for', () => {
  render(<BeforeAfter />)

  expect(pressed()).toBe('Beginner')
  expect(screen.getByText(/Every step explained/)).toBeInTheDocument()
  act(() => vi.advanceTimersByTime(LEVEL_MS))
  expect(pressed()).toBe('Hobbyist')
  expect(screen.getByText('Melt the butter, then stir in the sugar.')).toBeInTheDocument()
  act(() => vi.advanceTimersByTime(LEVEL_MS))
  expect(pressed()).toBe('Expert')
  expect(screen.getByText(/short version/)).toBeInTheDocument()
  act(() => vi.advanceTimersByTime(LEVEL_MS))
  expect(pressed()).toBe('Beginner')
})

test('picking a Level stays on it', () => {
  render(<BeforeAfter />)

  fireEvent.click(screen.getByRole('button', { name: 'Expert' }))
  act(() => vi.advanceTimersByTime(LEVEL_MS * 3))

  expect(pressed()).toBe('Expert')
})

test('with less motion asked for, it stays on Beginner', () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('reduce') }))
  render(<BeforeAfter />)

  act(() => vi.advanceTimersByTime(LEVEL_MS * 2))

  expect(pressed()).toBe('Beginner')
})
