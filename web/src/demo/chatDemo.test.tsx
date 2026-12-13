import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ChatDemo } from './ChatDemo'
import { framesFor, MESSAGE, REPLY, type Phase } from './chatDemoScript'

// The Demo's drawing of Recipe chat: the Reader's message, the reply streaming in, the recipe
// changing in sage, then round again; a Pause button; with less motion, whole texts and fades.

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const drawing = () => screen.getByTestId('chat-drawing')
const phase = () => drawing().dataset.phase
const part = (id: string) => screen.getByTestId(id)
const shown = (id: string) => expect(part(id)).toHaveClass('opacity-100')
const hidden = (id: string) => expect(part(id)).toHaveClass('opacity-0')

/** Plays the script on, a frame at a time, until the first frame of `to` is on screen. */
function playTo(to: Phase, reduced = false) {
  const frames = framesFor(reduced)
  let steps = 0
  do {
    act(() => vi.advanceTimersByTime(frames[Number(drawing().dataset.frame)].ms))
    steps += 1
  } while (phase() !== to && steps <= frames.length)
  expect(phase()).toBe(to)
}

test('the drawing is decorative: one description for screen readers, nothing to tab to inside', () => {
  render(<ChatDemo />)

  expect(screen.getByRole('figure')).toHaveAccessibleName(/writes “I don't have a sieve\. Can I use a whisk\?”/)
  expect(drawing()).toHaveAttribute('aria-hidden', 'true')
  expect(drawing()).toHaveAttribute('inert')
  expect(screen.getAllByRole('button')).toHaveLength(1)
})

test('it opens on the panel’s first view, and the recipe as written', () => {
  render(<ChatDemo />)

  expect(phase()).toBe('intro')
  shown('intro')
  const panel = within(drawing())
  expect(panel.getByText('Ask about the recipe')).toBeInTheDocument()
  expect(panel.getByText('I only have a 9x13 pan.')).toBeInTheDocument()
  expect(panel.getByText('AI suggestions')).toBeInTheDocument()
  hidden('toggle')
  hidden('tile-whisk')
  shown('original-5.1')
  expect(part('tile-sieve')).not.toHaveAttribute('data-chat-mark')
})

test('the Reader types and sends; the reply streams in a word at a time with the caret', () => {
  render(<ChatDemo />)

  playTo('typing')
  expect(part('composer')).toHaveTextContent(/^I$/)
  playTo('thinking')
  hidden('intro')
  shown('thinking')
  expect(screen.getByText(MESSAGE)).toBeInTheDocument()

  playTo('streaming')
  expect(part('said')).toHaveTextContent(/^Yes,$/)
  expect(part('caret')).toBeInTheDocument()
  // The words to come are there, unseen, so the reply keeps its height.
  expect(part('reply')).toHaveTextContent(REPLY)
  act(() => vi.advanceTimersByTime(framesFor(false).find((f) => f.phase === 'streaming')!.ms))
  expect(part('said')).toHaveTextContent(/^Yes, a$/)

  playTo('updating')
  expect(part('said')).toHaveTextContent(REPLY)
  expect(screen.queryByTestId('caret')).not.toBeInTheDocument()
  shown('updating')
})

test('the edits land: the sage line, the sieve struck, a whisk on sage, 5.1 reworded, “With my changes” on', () => {
  render(<ChatDemo />)

  playTo('landed')

  shown('landed')
  expect(part('landed')).toHaveTextContent('Changes and additions are in sage green on the recipe.')
  shown('toggle')
  expect(within(part('toggle')).getByRole('radio', { name: 'With my changes', hidden: true })).toHaveAttribute('aria-checked', 'true')
  expect(part('tile-sieve')).toHaveAttribute('data-chat-mark')
  expect(part('tile-sieve')).toHaveClass('opacity-45', 'grayscale')
  shown('tile-whisk')
  expect(part('tile-whisk').querySelector('.bg-sage-soft')).not.toBeNull()
  shown('changed-5.1')
  hidden('original-5.1')
  const sage = [...part('changed-5.1').querySelectorAll('ins')].map((ins) => ins.textContent?.replace(/changed: | end of change/g, ''))
  expect(sage).toEqual(['Use', 'the', 'whisk', 'to', 'whisk', 'so', 'there', 'are', 'no'])
})

test('after a pause on the changed recipe it starts again', () => {
  render(<ChatDemo />)

  playTo('landed')
  act(() => vi.advanceTimersByTime(framesFor(false).at(-1)!.ms))

  expect(phase()).toBe('intro')
  hidden('toggle')
  shown('original-5.1')
})

test('Pause stops it where it is, and Play goes on', () => {
  render(<ChatDemo />)
  playTo('streaming')

  fireEvent.click(screen.getByRole('button', { name: 'Pause the chat drawing' }))
  act(() => vi.advanceTimersByTime(60_000))
  expect(phase()).toBe('streaming')
  expect(part('said')).toHaveTextContent(/^Yes,$/)

  fireEvent.click(screen.getByRole('button', { name: 'Play the chat drawing' }))
  playTo('landed')
})

test('with less motion it still plays, the message and reply whole, with no caret', () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('reduce') }))
  render(<ChatDemo />)

  playTo('typing', true)
  expect(part('composer')).toHaveTextContent(MESSAGE)
  playTo('streaming', true)
  expect(part('said')).toHaveTextContent(REPLY)
  expect(screen.queryByTestId('caret')).not.toBeInTheDocument()
  expect(part('reply').parentElement).toHaveClass('duration-[900ms]')
  playTo('landed', true)
  shown('changed-5.1')
})
