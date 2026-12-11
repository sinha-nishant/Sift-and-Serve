import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BeforeAfter, FADE_MS, LEVEL_MS } from './BeforeAfter'

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const pressed = () => screen.getByRole('button', { pressed: true }).querySelector('b')?.textContent?.replace(':', '')
const after = () => screen.getByTestId('after')
const nextLevel = () => act(() => vi.advanceTimersByTime(LEVEL_MS + FADE_MS))

test('the Level buttons carry the recipe page’s lines, above the fading After box', () => {
  render(<BeforeAfter />)

  const levels = screen.getAllByRole('button')
  expect(levels.map((b) => b.textContent)).toEqual([
    'Beginner: Talk me through it, with tips at every step',
    'Hobbyist: Light supervision',
    'Expert: I don’t need instructions, I need a stopwatch',
  ])
  expect(after()).not.toContainElement(levels[0])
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
  expect(screen.getByText(/^Mix the sugar and eggs, then the date syrup\. Once/).closest('ol')).not.toHaveAttribute('aria-hidden', 'true')
  nextLevel()
  expect(pressed()).toBe('Expert')
  nextLevel()
  expect(pressed()).toBe('Beginner')
})

test('picking a Level stays on it, fully shown', () => {
  render(<BeforeAfter />)

  act(() => vi.advanceTimersByTime(LEVEL_MS))
  fireEvent.click(screen.getByRole('button', { name: /^Expert:/ }))
  act(() => vi.advanceTimersByTime((LEVEL_MS + FADE_MS) * 3))

  expect(pressed()).toBe('Expert')
  expect(after()).toHaveClass('opacity-100')
})

test('it plays even when the system asks for less motion', () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('reduce') }))
  render(<BeforeAfter />)

  nextLevel()

  expect(pressed()).toBe('Hobbyist')
})
