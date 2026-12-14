import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../../testQuery'
import { useState } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SIGNED_OUT_EVENT } from '../../account'
import { BASE_PATH } from '../../basePath'
import type { TurnstileApi } from '../../admin/Turnstile'
import { routes } from '../../routes'
import type { Factor } from '../recipe'
import { BROWNIES } from '../testRecipe'
import { ChatLauncher } from './ChatLauncher'

// The chat panel (spec-reader-chat §3, §14.1 Web) against a stubbed `fetch`: `chat/config`, the
// signed-in GET and DELETE, and `POST .../chat` answering with slice 04's golden stream files (the
// bytes FastAPI's encoder writes) or a JSON refusal, read by the real `useChat` and transport.

vi.mock('../../admin/supabase', () => ({
  getSupabase: async () => ({ auth: { getSession: async () => ({ data: { session: { access_token: 'token' } } }) } }),
}))

const files = import.meta.glob<string>('./fixtures/*.sse', { query: '?raw', import: 'default', eager: true })
function golden(name: string): string {
  const text = files[`./fixtures/${name}`]
  if (text === undefined) throw new Error(`no golden file ${name}`)
  return text
}
const sse = (text: string) => new Response(text, { headers: { 'content-type': 'text/event-stream' } })

// A stream the test writes to, part by part.
function liveStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c
    },
  })
  const encoder = new TextEncoder()
  return {
    response: new Response(body, { headers: { 'content-type': 'text/event-stream' } }),
    push: (...parts: object[]) =>
      act(async () => {
        for (const part of parts) controller.enqueue(encoder.encode(`data: ${JSON.stringify(part)}\n\n`))
        await new Promise((resolve) => setTimeout(resolve, 0))
      }),
    end: () =>
      act(async () => {
        controller.enqueue(encoder.encode('data: [DONE]\n\n'))
        controller.close()
        await new Promise((resolve) => setTimeout(resolve, 0))
      }),
  }
}

const CONFIG = { available: true, siteKey: 'site-key', day_used: 2, day_limit: 15, next_free_in_hours: null }
const COUNTS = { chat_used: 3, chat_limit: 10, day_used: 5, day_limit: 15, next_free_in_hours: null }

type Reply = Response | (() => Response)
type Setup = {
  config?: object | Response
  saved?: Response
  posts?: Reply[]
  signedIn?: boolean
  width?: number
  /** The DELETE's answer: 204 unless given. */
  deleted?: Response
}

let fetchMock: ReturnType<typeof vi.fn>
let posts: Reply[] = []

function stubWidth(width: number) {
  vi.stubGlobal('matchMedia', (query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0)
    return { matches: width >= min, media: query, addEventListener() {}, removeEventListener() {} }
  })
}

function stub({ config = CONFIG, saved, posts: replies = [], signedIn = false, width = 1200, deleted }: Setup = {}) {
  if (signedIn) localStorage.setItem('sb-example-auth-token', '{}')
  stubWidth(width)
  posts = [...replies]
  fetchMock = vi.fn((url: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    if (url === '/recipes/api/recipes/brownies/chat/config')
      return Promise.resolve(config instanceof Response ? config : Response.json(config))
    if (url === '/recipes/api/recipes/brownies/chat' && method === 'GET')
      return Promise.resolve(saved ?? Response.json({ detail: 'No chat on this Recipe.' }, { status: 404 }))
    if (url === '/recipes/api/recipes/brownies/chat' && method === 'DELETE')
      return Promise.resolve(deleted ?? new Response(null, { status: 204 }))
    if (url === '/recipes/api/recipes/brownies/chat' && method === 'POST') {
      const next = posts.shift()
      if (!next) throw new Error('No reply ready for this POST')
      return Promise.resolve(typeof next === 'function' ? next() : next)
    }
    return Promise.resolve(Response.json(BROWNIES))
  })
  vi.stubGlobal('fetch', fetchMock)
}

// Every POST's body and Authorization header, in order.
function sent(): { body: Record<string, unknown>; auth: string | null }[] {
  return fetchMock.mock.calls
    .filter(([, init]) => (init as RequestInit | undefined)?.method === 'POST')
    .map(([, init]) => {
      const request = init as RequestInit
      return {
        body: JSON.parse(String(request.body)) as Record<string, unknown>,
        auth: new Headers(request.headers).get('Authorization'),
      }
    })
}

// Cloudflare's widget, passing at once with a fresh token each time.
function stubTurnstile() {
  let n = 0
  const widgets = new Map<string, (token: string) => void>()
  const turnstile: TurnstileApi = {
    render: (_container, options) => {
      n += 1
      widgets.set(`widget-${n}`, options.callback)
      options.callback(`token-${n}`)
      return `widget-${n}`
    },
    reset: (id) => {
      n += 1
      widgets.get(id)?.(`token-${n}`)
    },
    remove: (id) => {
      widgets.delete(id)
    },
  }
  window.turnstile = turnstile
}

const switched = vi.fn()

function Harness({ start = 1 }: { start?: Factor }) {
  const [factor, setFactor] = useState<Factor>(start)
  return (
    <ChatLauncher
      recipe={BROWNIES}
      level="hobbyist"
      factor={factor}
      switchScale={(next) => {
        switched(next)
        setFactor(next)
      }}
    />
  )
}

async function openChat() {
  renderWithQuery(<Harness />)
  fireEvent.click(await screen.findByRole('button', { name: /Ask about the recipe/ }))
  return screen.findByRole('complementary', { name: 'Recipe chat' })
}

async function type(panel: HTMLElement, text: string) {
  const box = within(panel).getByRole('textbox', { name: 'Message' })
  await waitFor(() => expect(within(panel).getByRole('button', { name: 'Send' })).toBeDisabled())
  fireEvent.change(box, { target: { value: text } })
  const send = within(panel).getByRole('button', { name: 'Send' })
  await waitFor(() => expect(send).toBeEnabled())
  fireEvent.click(send)
}

beforeEach(() => {
  stubTurnstile()
  sessionStorage.clear()
  switched.mockReset()
})

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.removeItem('sb-example-auth-token')
  delete window.turnstile
})

describe('whether chat shows', () => {
  it('shows nothing while chat/config says chat is off', async () => {
    stub({ config: { ...CONFIG, available: false, siteKey: null } })
    renderWithQuery(<Harness />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/recipes/api/recipes/brownies/chat/config', expect.anything()))
    await act(async () => {})
    expect(screen.queryByRole('button', { name: /Ask about the recipe/ })).toBeNull()
    expect(screen.queryByRole('complementary')).toBeNull()
  })

  it('loads no panel until the Reader opens chat', async () => {
    stub()
    renderWithQuery(<Harness />)
    const tab = await screen.findByRole('button', { name: /Ask about the recipe/ })
    expect(screen.queryByRole('complementary')).toBeNull()
    expect(within(tab).queryByRole('img', { name: 'Has a chat' })).toBeNull()
  })
})

describe('an anonymous Reader', () => {
  it('sees the first open: the signed-out box, the intro, the chips and the counter', async () => {
    stub()
    const panel = await openChat()
    expect(within(panel).getByRole('heading', { name: 'Ask about the recipe' })).toBeInTheDocument()
    const log = within(panel).getByRole('log', { name: 'Chat' })
    expect(log).toHaveAttribute('aria-live', 'polite')
    expect(log).toHaveTextContent('This chat isn’t saved. It’s gone when you close this tab.')
    expect(log).toHaveTextContent('Tell me what you don’t have, or ask about the recipe.')
    expect(within(log).getByRole('button', { name: 'I only have a 9x13 pan.' })).toBeInTheDocument()
    expect(within(panel).getByText('AI suggestions')).toBeInTheDocument()
    expect(within(panel).getByText('0 of 10 in this chat · 2 of 15 today')).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: 'Start over' })).toBeNull()
    const box = within(panel).getByRole('textbox', { name: 'Message' })
    expect(box).toHaveAttribute('placeholder', 'I don’t have a…')
    expect(box).toHaveAttribute('maxLength', '500')
    expect(within(panel).getByRole('button', { name: 'Send' })).toBeDisabled()
  })

  it('sends the first message with Turnstile, keeps the blob in sessionStorage and sends it next time', async () => {
    stub({ posts: [sse(golden('anonymous-first.sse')), sse(golden('message.sse'))] })
    const panel = await openChat()
    await type(panel, 'I only have butter.')

    expect(await within(panel).findByText('Use coconut oil in place of the butter.')).toBeInTheDocument()
    expect(sent()[0]!.body).toEqual({
      kind: 'message',
      text: 'I only have butter.',
      level: 'hobbyist',
      scale: 1,
      turnstile: 'token-1',
    })
    expect(sent()[0]!.auth).toBeNull()
    await waitFor(() => expect(within(panel).getByText('1 of 10 in this chat · 1 of 15 today')).toBeInTheDocument())
    const kept = JSON.parse(sessionStorage.getItem('recipes.chat.brownies') ?? '{}') as Record<string, unknown>
    expect(kept.blob).toBe('eyJjaGF0X2tleSI6Ii4uLiJ9.c2lnbmF0dXJl')
    expect(kept.chatKey).toBe('k3y-from-the-server')
    expect(kept.firstLevel).toBe('hobbyist')

    await type(panel, 'And no sieve?')
    expect(await within(panel).findByText('You can skip the sieve: whisk the cocoa into the flour.')).toBeInTheDocument()
    expect(sent()[1]!.body).toEqual({
      kind: 'message',
      text: 'And no sieve?',
      level: 'hobbyist',
      scale: 1,
      blob: 'eyJjaGF0X2tleSI6Ii4uLiJ9.c2lnbmF0dXJl',
    })
    expect(within(panel).getByText('3 of 10 in this chat · 5 of 15 today')).toBeInTheDocument()
  })

  it('a chip sends its text as the message', async () => {
    stub({ posts: [sse(golden('message.sse'))] })
    const panel = await openChat()
    const chip = within(panel).getByRole('button', { name: 'I only have a 9x13 pan.' })
    await waitFor(() => expect(chip).toBeEnabled())
    fireEvent.click(chip)
    await within(panel).findByText('You can skip the sieve: whisk the cocoa into the flour.')
    expect(sent()[0]!.body).toMatchObject({ kind: 'message', text: 'I only have a 9x13 pan.' })
  })

  it('shows Thinking, then the streaming reply with a caret, then Updating the recipe, then the sage line', async () => {
    const live = liveStream()
    stub({ posts: [live.response] })
    const panel = await openChat()
    await type(panel, 'No sieve.')

    // Read out as a status, its text not hidden.
    expect((await within(panel).findByText('Thinking…')).closest('[role="status"]')).not.toBeNull()
    expect(within(panel).getByRole('textbox', { name: 'Message' })).toBeDisabled()

    await live.push(
      { type: 'start', messageId: 'm1', messageMetadata: COUNTS },
      { type: 'text-start', id: 'reply' },
      { type: 'text-delta', id: 'reply', delta: 'Whisk the ' },
    )
    expect(within(panel).queryByText('Thinking…')).toBeNull()
    expect(within(panel).getByText(/Whisk the/)).toBeInTheDocument()
    expect(within(panel).getByTestId('caret')).toBeInTheDocument()

    await live.push(
      { type: 'text-delta', id: 'reply', delta: 'flour.' },
      { type: 'text-end', id: 'reply' },
      { type: 'data-options', data: { options: ['Skip the sieve', 'Use a whisk instead'] } },
    )
    expect(within(panel).queryByTestId('caret')).toBeNull()
    expect(within(panel).getByRole('status')).toHaveTextContent('Updating the recipe…')
    // Everything waits while the reply streams.
    for (const option of within(within(panel).getByRole('group', { name: 'Options' })).getAllByRole('button'))
      expect(option).toBeDisabled()

    await live.push({
      type: 'data-chat-edits',
      data: { lines: { changed: 1, added: 0, removed: 0 }, equipment: { added: 1, removed: 1 }, levels: ['hobbyist'] },
    })
    expect(within(panel).queryByText('Updating the recipe…')).toBeNull()
    await live.push({ type: 'finish' })
    await live.end()

    expect(within(panel).getByText('Changes and additions are in sage green on the recipe.')).toBeInTheDocument()
    // "Show me" is the phone's: it closes the sheet.
    expect(within(panel).queryByRole('button', { name: 'Show me' })).toBeNull()
    await waitFor(() => expect(within(panel).getByRole('textbox', { name: 'Message' })).toBeEnabled())
    const kept = JSON.parse(sessionStorage.getItem('recipes.chat.brownies') ?? '{}') as Record<string, unknown>
    expect(kept.editLevel).toBe('hobbyist')
  })

  it('taps an Option: sent as a tap, shown as the Reader’s, the others disabled; Switch to 2× moves the Scale', async () => {
    stub({ posts: [sse(golden('message.sse')), sse(golden('tap-with-edits.sse'))] })
    const panel = await openChat()
    await type(panel, 'No sieve.')
    const group = await within(panel).findByRole('group', { name: 'Options' })
    const whisk = within(group).getByRole('button', { name: 'Use a whisk instead' })
    await waitFor(() => expect(whisk).toBeEnabled())
    fireEvent.click(whisk)

    expect(await within(panel).findByText('Done. I’ve switched to the 9x13 pan.'.replace('’', "'"))).toBeInTheDocument()
    expect(sent()[1]!.body).toEqual({ kind: 'tap', option: 'Use a whisk instead', level: 'hobbyist', scale: 1 })
    expect(within(panel).getByText('Chose:', { exact: false })).toHaveClass('sr-only')
    expect(within(group).getByRole('button', { name: 'Use a whisk instead' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(group).getByRole('button', { name: 'Skip the sieve' })).toBeDisabled()

    expect(within(panel).getByText('Doesn’t use a message')).toBeInTheDocument()
    fireEvent.click(within(panel).getByRole('button', { name: 'Switch to 2×' }))
    expect(switched).toHaveBeenCalledWith(2)
    expect(await within(panel).findByText('Switched to 2× · 9×13 rectangular pan')).toBeInTheDocument()
    expect(within(panel).getByText('Changes and additions are in sage green on the recipe.')).toBeInTheDocument()
    // The free call's corrected counts.
    expect(within(panel).getByText('2 of 10 in this chat · 4 of 15 today')).toBeInTheDocument()
  })

  it('enables only the latest reply’s Options', async () => {
    stub({ posts: [sse(golden('message.sse')), sse(golden('anonymous-first.sse'))] })
    const panel = await openChat()
    await type(panel, 'No sieve.')
    await within(panel).findByRole('group', { name: 'Options' })
    await type(panel, 'And butter?')
    await within(panel).findByText('Use coconut oil in place of the butter.')
    const [older, latest] = within(panel).getAllByRole('group', { name: 'Options' })
    for (const option of within(older!).getAllByRole('button')) expect(option).toBeDisabled()
    await waitFor(() => expect(within(latest!).getByRole('button', { name: 'Use coconut oil' })).toBeEnabled())
  })

  it('failed edits: the reply stays, Try again resends the same message and the new reply replaces it', async () => {
    stub({ posts: [sse(golden('edits-failed.sse')), sse(golden('message.sse'))] })
    const panel = await openChat()
    await type(panel, 'Swap the butter.')

    expect((await within(panel).findByText(/I couldn’t make that change to the recipe\./)).parentElement).toHaveTextContent(
      'I couldn’t make that change to the recipe. Nothing on the page changed.',
    )
    expect(within(panel).getByText('Here’s the change.'.replace('’', "'"))).toBeInTheDocument()
    expect(within(panel).getByText('Trying again doesn’t use a message.')).toBeInTheDocument()
    const again = within(panel).getByRole('button', { name: 'Try again' })
    await waitFor(() => expect(again).toBeEnabled())
    fireEvent.click(again)

    expect(await within(panel).findByText('You can skip the sieve: whisk the cocoa into the flour.')).toBeInTheDocument()
    expect(within(panel).queryByText(/I couldn’t make that change/)).toBeNull()
    expect(within(panel).queryByText("Here's the change.")).toBeNull()
    expect(sent()[1]!.body).toMatchObject({ kind: 'message', text: 'Swap the butter.' })
    expect(within(panel).getAllByText('Swap the butter.')).toHaveLength(1)
  })

  it('an interrupted reply is dropped, with Try again', async () => {
    stub({ posts: [sse(golden('error-mid-stream.sse')), sse(golden('message.sse'))] })
    const panel = await openChat()
    await type(panel, 'No sieve.')

    const alert = await within(panel).findByRole('alert')
    expect(alert).toHaveTextContent('The reply was interrupted.')
    expect(within(panel).queryByText(/You can/)).toBeNull()
    const again = within(alert).getByRole('button', { name: 'Try again' })
    await waitFor(() => expect(again).toBeEnabled())
    fireEvent.click(again)
    expect(await within(panel).findByText('You can skip the sieve: whisk the cocoa into the flour.')).toBeInTheDocument()
    expect(within(panel).queryByRole('alert')).toBeNull()
    // The first call never completed, so the resend still needs (and has) a new Turnstile token.
    expect(sent()[1]!.body).toMatchObject({ kind: 'message', text: 'No sieve.' })
    expect(sent()[1]!.body.turnstile).toBeDefined()
  })

  it.each([
    [503, { detail: 'Recipe chat is resting for now. Try again later.' }, 'Recipe chat is resting for now. Try again later.'],
    [429, { detail: 'The chat is busy. Try again in a minute.' }, 'The chat is busy. Try again in a minute.'],
    [400, { detail: "The check that you're not a bot didn't pass. Try it again." }, 'The check that you’re not a bot didn’t pass. Try it again.'],
  ])('a %i before the stream shows its box and gives the message back', async (status, body, words) => {
    stub({ posts: [Response.json(body, { status })] })
    const panel = await openChat()
    await type(panel, 'No sieve.')
    expect(await within(panel).findByRole('alert')).toHaveTextContent(words)
    expect(within(panel).queryByRole('button', { name: 'Try again' })).toBeNull()
    expect(within(panel).getByRole('textbox', { name: 'Message' })).toHaveValue('No sieve.')
    expect(within(within(panel).getByRole('log')).queryByText('No sieve.')).toBeNull()
  })

  it('the chat limit replaces the message box and disables the Options', async () => {
    stub({
      posts: [
        sse(golden('message.sse')),
        Response.json(
          { detail: 'This chat has used its 10 messages.', limit_kind: 'chat', used: 10, limit: 10 },
          { status: 429 },
        ),
      ],
    })
    const panel = await openChat()
    await type(panel, 'No sieve.')
    await within(panel).findByRole('group', { name: 'Options' })
    await type(panel, 'And more?')

    expect(await within(panel).findByText('This chat has used its 10 messages.')).toBeInTheDocument()
    expect(within(panel).getByRole('status')).toHaveTextContent(
      'This chat has used its 10 messages. Your changes stay. Start over to begin a new chat.',
    )
    expect(within(panel).queryByRole('textbox', { name: 'Message' })).toBeNull()
    for (const option of within(within(panel).getByRole('group', { name: 'Options' })).getAllByRole('button'))
      expect(option).toBeDisabled()
  })

  it('the day limit says when the next message is free', async () => {
    stub({
      posts: [
        Response.json(
          { detail: 'x', limit_kind: 'day', used: 15, limit: 15, next_free_in_hours: 3 },
          { status: 429, headers: { 'Retry-After': '10800' } },
        ),
      ],
    })
    const panel = await openChat()
    await type(panel, 'No sieve.')
    expect(await within(panel).findByRole('status')).toHaveTextContent(
      'You’ve used all 15 chat messages for today. The next one is free in about 3 hours. Your changes stay.',
    )
  })

  it('the day limit from chat/config shows before any message, worded “about an hour”', async () => {
    stub({ config: { ...CONFIG, day_used: 15, next_free_in_hours: 1 } })
    const panel = await openChat()
    expect(within(panel).getByRole('status')).toHaveTextContent('The next one is free in about an hour.')
    expect(within(panel).queryByRole('textbox')).toBeNull()
  })

  it('an expired chat keeps its messages, read-only', async () => {
    stub({
      posts: [
        sse(golden('message.sse')),
        Response.json({ detail: 'This chat has ended. Start over to begin a new one.', code: 'chat_expired' }, { status: 400 }),
      ],
    })
    const panel = await openChat()
    await type(panel, 'No sieve.')
    await within(panel).findByRole('group', { name: 'Options' })
    await type(panel, 'And more?')

    expect(await within(panel).findByRole('status')).toHaveTextContent('This chat has ended. Start over to begin a new one.')
    expect(within(panel).getByText('You can skip the sieve: whisk the cocoa into the flour.')).toBeInTheDocument()
    expect(within(panel).queryByRole('textbox')).toBeNull()
    for (const option of within(within(panel).getByRole('group', { name: 'Options' })).getAllByRole('button'))
      expect(option).toBeDisabled()
  })

  it('restores the tab’s chat after a reload: the dot, then the messages', async () => {
    sessionStorage.setItem(
      'recipes.chat.brownies',
      JSON.stringify({
        blob: 'blob-1',
        messages: [
          { id: 'u1', role: 'user', parts: [{ type: 'text', text: 'No sieve.' }] },
          { id: 'a1', role: 'assistant', metadata: COUNTS, parts: [{ type: 'text', text: 'Whisk it.' }] },
        ],
      }),
    )
    stub({ posts: [sse(golden('message.sse'))] })
    renderWithQuery(<Harness />)
    const tab = await screen.findByRole('button', { name: /Ask about the recipe/ })
    await waitFor(() => expect(within(tab).getByRole('img', { name: 'Has a chat' })).toBeInTheDocument())
    fireEvent.click(tab)
    const panel = await screen.findByRole('complementary', { name: 'Recipe chat' })
    expect(within(panel).getByText('Whisk it.')).toBeInTheDocument()
    expect(within(panel).getByText('3 of 10 in this chat · 5 of 15 today')).toBeInTheDocument()
    // A reload needs no new Turnstile: the blob goes with the next message.
    await type(panel, 'Thanks')
    await within(panel).findByText('You can skip the sieve: whisk the cocoa into the flour.')
    expect(sent()[0]!.body).toEqual({ kind: 'message', text: 'Thanks', level: 'hobbyist', scale: 1, blob: 'blob-1' })
  })

  it('Start over asks first, then drops the tab’s chat', async () => {
    stub({ posts: [sse(golden('anonymous-first.sse'))] })
    const panel = await openChat()
    await type(panel, 'Butter?')
    await within(panel).findByText('Use coconut oil in place of the butter.')

    fireEvent.click(within(panel).getByRole('button', { name: 'Start over' }))
    const confirm = within(panel).getByRole('alertdialog', { name: 'Start over' })
    expect(confirm).toHaveTextContent('Start over? This clears the chat and your changes to the recipe.')
    fireEvent.click(within(confirm).getByRole('button', { name: 'Keep' }))
    expect(within(panel).queryByRole('alertdialog')).toBeNull()
    expect(within(panel).getByText('Use coconut oil in place of the butter.')).toBeInTheDocument()

    fireEvent.click(within(panel).getByRole('button', { name: 'Start over' }))
    fireEvent.click(within(panel).getByRole('button', { name: 'Clear chat and changes' }))
    await waitFor(() => expect(within(panel).queryByText('Use coconut oil in place of the butter.')).toBeNull())
    expect(sessionStorage.getItem('recipes.chat.brownies')).toBeNull()
    expect(within(panel).getByText(/Tell me what you don’t have/)).toBeInTheDocument()
    expect(within(panel).getByText('0 of 10 in this chat · 1 of 15 today')).toBeInTheDocument()
    expect(fetchMock.mock.calls.some(([, init]) => (init as RequestInit | undefined)?.method === 'DELETE')).toBe(false)
  })
})

const SAVED = {
  messages: [
    { id: 'turn-1-reader', role: 'user', parts: [{ type: 'text', text: 'No sieve.' }] },
    {
      id: 'turn-1',
      role: 'assistant',
      parts: [
        { type: 'text', text: 'Skip it or whisk.' },
        { type: 'data-options', data: { options: ['Skip the sieve', 'Use a whisk instead'], tapped: 'Use a whisk instead' } },
      ],
    },
    { id: 'turn-2-reader', role: 'user', parts: [{ type: 'text', text: 'Use a whisk instead' }] },
    {
      id: 'turn-2',
      role: 'assistant',
      parts: [
        { type: 'text', text: 'Done.' },
        {
          type: 'data-chat-edits',
          data: { lines: { changed: 0, added: 0, removed: 0 }, equipment: { added: 1, removed: 1 }, levels: ['hobbyist'] },
        },
      ],
    },
  ],
  version: { number: 1, published_at: '2026-12-01T00:00:00Z' },
  live_version: { number: 1, published_at: '2026-12-01T00:00:00Z' },
  state: { level: 'hobbyist', has_edits: true, level_states: {}, counts: { ...COUNTS, chat_used: 2 } },
}

describe('a signed-in person', () => {
  it('gets their chat back: the bubbles, the tapped Option, the counts, and no signed-out box', async () => {
    stub({ signedIn: true, saved: Response.json(SAVED), posts: [sse(golden('message.sse'))] })
    renderWithQuery(<Harness />)
    const tab = await screen.findByRole('button', { name: /Ask about the recipe/ })
    await waitFor(() => expect(within(tab).getByRole('img', { name: 'Has a chat' })).toBeInTheDocument())
    fireEvent.click(tab)
    const panel = await screen.findByRole('complementary', { name: 'Recipe chat' })

    expect(within(panel).queryByText(/This chat isn’t saved/)).toBeNull()
    expect(within(panel).getByText('Done.')).toBeInTheDocument()
    const group = within(panel).getByRole('group', { name: 'Options' })
    expect(within(group).getByRole('button', { name: 'Use a whisk instead' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(group).getByRole('button', { name: 'Skip the sieve' })).toBeDisabled()
    expect(within(panel).getByText('Chose:', { exact: false })).toHaveClass('sr-only')
    expect(within(panel).getByText('2 of 10 in this chat · 5 of 15 today')).toBeInTheDocument()
    expect(within(panel).getByText('Changes and additions are in sage green on the recipe.')).toBeInTheDocument()

    const get = fetchMock.mock.calls.find(([url, init]) => url === '/recipes/api/recipes/brownies/chat' && !(init as RequestInit)?.method)
    expect(new Headers((get![1] as RequestInit).headers).get('Authorization')).toBe('Bearer token')

    await type(panel, 'Thanks')
    await within(panel).findByText('You can skip the sieve: whisk the cocoa into the flour.')
    expect(sent()[0]).toEqual({
      body: { kind: 'message', text: 'Thanks', level: 'hobbyist', scale: 1 },
      auth: 'Bearer token',
    })
  })

  it('a refused check shows its detail in place of the message box', async () => {
    stub({
      signedIn: true,
      saved: Response.json({ detail: 'Finish signing in with your authenticator first.' }, { status: 403 }),
    })
    renderWithQuery(<Harness />)
    fireEvent.click(await screen.findByRole('button', { name: /Ask about the recipe/ }))
    const panel = await screen.findByRole('complementary', { name: 'Recipe chat' })
    expect(await within(panel).findByText('Finish signing in with your authenticator first.')).toBeInTheDocument()
    expect(within(panel).queryByRole('textbox', { name: 'Message' })).toBeNull()
  })

  it('a refused token on chat/config is the refused state too', async () => {
    stub({ signedIn: true, config: Response.json({ detail: 'Your sign-in has expired.' }, { status: 401 }) })
    const panel = await openChat()
    expect(within(panel).getByText('Your sign-in has expired.')).toBeInTheDocument()
    expect(within(panel).queryByRole('textbox', { name: 'Message' })).toBeNull()
  })

  it('Start over deletes the chat on the server', async () => {
    stub({ signedIn: true, saved: Response.json(SAVED) })
    const panel = await openChat()
    await within(panel).findByText('Done.')
    fireEvent.click(within(panel).getByRole('button', { name: 'Start over' }))
    fireEvent.click(within(panel).getByRole('button', { name: 'Clear chat and changes' }))
    await waitFor(() => expect(within(panel).queryByText('Done.')).toBeNull())
    expect(
      fetchMock.mock.calls.some(
        ([url, init]) => url === '/recipes/api/recipes/brownies/chat' && (init as RequestInit)?.method === 'DELETE',
      ),
    ).toBe(true)
    expect(within(panel).getByText('0 of 10 in this chat · 5 of 15 today')).toBeInTheDocument()
  })

  it('a Start over the server refuses keeps the chat and the draft, says so, and can be tried again', async () => {
    stub({ signedIn: true, saved: Response.json(SAVED), deleted: Response.json({ detail: 'Try again.' }, { status: 503 }) })
    const panel = await openChat()
    await within(panel).findByText('Done.')
    fireEvent.change(within(panel).getByRole('textbox', { name: 'Message' }), { target: { value: 'Half the sugar?' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Start over' }))
    const confirm = within(panel).getByRole('alertdialog', { name: 'Start over' })
    // The confirmation takes focus.
    expect(within(confirm).getByRole('button', { name: 'Keep' })).toHaveFocus()

    fireEvent.click(within(confirm).getByRole('button', { name: 'Clear chat and changes' }))

    expect(await within(confirm).findByRole('alert')).toHaveTextContent('Couldn’t start over. Try again in a moment.')
    expect(within(panel).getByText('Done.')).toBeInTheDocument()
    expect(within(panel).getByRole('textbox', { name: 'Message' })).toHaveValue('Half the sugar?')
  })

  it('Escape in the Start over confirmation cancels it and leaves the panel open', async () => {
    stub({ signedIn: true, saved: Response.json(SAVED) })
    const panel = await openChat()
    await within(panel).findByText('Done.')
    const startOver = within(panel).getByRole('button', { name: 'Start over' })
    fireEvent.click(startOver)
    const keep = within(panel).getByRole('button', { name: 'Keep' })

    fireEvent.keyDown(keep, { key: 'Escape' })

    expect(within(panel).queryByRole('alertdialog')).toBeNull()
    expect(screen.getByRole('complementary', { name: 'Recipe chat' })).toBeInTheDocument()
    expect(startOver).toHaveFocus()
  })

  it('signing out resets the panel to an empty anonymous chat', async () => {
    stub({ signedIn: true, saved: Response.json(SAVED) })
    const panel = await openChat()
    await within(panel).findByText('Done.')
    act(() => {
      localStorage.removeItem('sb-example-auth-token')
      window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
    })
    await waitFor(() => expect(within(panel).queryByText('Done.')).toBeNull())
    expect(within(panel).getByText(/This chat isn’t saved/)).toBeInTheDocument()
    expect(within(panel).getByText(/Tell me what you don’t have/)).toBeInTheDocument()
  })

  it('the Admin sees no counter', async () => {
    stub({ signedIn: true, config: { ...CONFIG, day_used: null, day_limit: null } })
    const panel = await openChat()
    expect(within(panel).getByText('AI suggestions')).toBeInTheDocument()
    expect(within(panel).queryByText(/in this chat/)).toBeNull()
  })
})

// ---------- layouts (jsdom has no layout: matchMedia stubs and classes) ----------

describe('layouts', () => {
  function renderPage() {
    const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [`${BASE_PATH}/brownies`] })
    return renderWithQuery(<RouterProvider router={router} />)
  }

  it('from 1024 px a corner button opens a floating card, and the page keeps its width', async () => {
    stub({ width: 1470 })
    const { container } = renderPage()
    const button = await screen.findByRole('button', { name: /Ask about the recipe/ })
    expect(button).toHaveClass('right-6', 'rounded-full')
    expect(button).toHaveStyle({ bottom: '24px' })
    expect(screen.queryByTestId('peek-spacer')).toBeNull()

    fireEvent.click(button)
    const panel = await screen.findByRole('complementary', { name: 'Recipe chat' })
    expect(panel).toHaveAttribute('data-layout', 'corner')
    expect(panel).toHaveClass('right-6', 'w-[304px]', 'rounded-[20px]', 'motion-safe:animate-chat-rise')
    expect(panel).toHaveStyle({ bottom: '24px' })
    expect(panel).not.toHaveAttribute('aria-modal')
    // Turnstile's 300 px widget takes the card's side padding (its content is 270 px), centred.
    expect(within(panel).getByTestId('turnstile-slot')).toHaveClass('-mx-4', 'flex', 'justify-center')
    // The button hides while the card is open; the page is not narrowed or made inert.
    expect(screen.queryByRole('button', { name: /Ask about the recipe/ })).toBeNull()
    expect(container.firstElementChild?.className).not.toMatch(/pr-\[/)
    expect(container.querySelector('[inert]')).toBeNull()

    fireEvent.click(within(panel).getByRole('button', { name: 'Close chat' }))
    expect(screen.queryByRole('complementary', { name: 'Recipe chat' })).toBeNull()
    expect(screen.getByRole('button', { name: /Ask about the recipe/ })).toBeInTheDocument()
  })

  it('while timers run, the corner button and the card sit 24 px above the Step timer bar', async () => {
    stub({ width: 1470 })
    // Stands in for the Step timer bar (jsdom has no layout, so its height is stubbed).
    const bar = document.createElement('div')
    bar.setAttribute('role', 'region')
    bar.setAttribute('aria-label', 'Timers')
    Object.defineProperty(bar, 'offsetHeight', { configurable: true, value: 84 })
    document.body.append(bar)
    try {
      renderPage()
      const button = await screen.findByRole('button', { name: /Ask about the recipe/ })
      await waitFor(() => expect(button).toHaveStyle({ bottom: '108px' }))
      fireEvent.click(button)
      const panel = await screen.findByRole('complementary', { name: 'Recipe chat' })
      expect(panel).toHaveStyle({ bottom: '108px' })
    } finally {
      bar.remove()
    }
  })

  it('on a laptop the page leaves room after its footer for the corner button', async () => {
    stub({ width: 1470 })
    renderPage()
    await screen.findByRole('button', { name: /Ask about the recipe/ })
    const spacer = screen.getByTestId('corner-spacer')
    expect(spacer).toHaveStyle({ height: '72px' })
    const footer = document.querySelector('footer')!
    expect(footer.compareDocumentPosition(spacer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('at exactly 1024 px it is still the corner button, not the peek bar', async () => {
    stub({ width: 1024 })
    renderPage()
    const button = await screen.findByRole('button', { name: /Ask about the recipe/ })
    expect(button).toHaveClass('right-6')
    expect(button).not.toHaveClass('inset-x-0')
  })

  it('under 1024 px a peek bar opens a sheet that is not modal', async () => {
    stub({ width: 800, posts: [sse(golden('tap-with-edits.sse'))] })
    const { container } = renderPage()
    const peek = await screen.findByRole('button', { name: /Ask about the recipe/ })
    expect(peek).toHaveClass('inset-x-0')
    expect(screen.getByTestId('peek-spacer')).toBeInTheDocument()
    expect(screen.queryByTestId('corner-spacer')).toBeNull()
    fireEvent.click(peek)
    const sheet = await screen.findByRole('complementary', { name: 'Recipe chat' })
    expect(sheet).toHaveAttribute('data-layout', 'sheet')
    expect(sheet).toHaveClass('rounded-t-[20px]')
    expect(sheet).not.toHaveAttribute('aria-modal')
    expect(within(sheet).getByTestId('turnstile-slot')).not.toHaveClass('-mx-4')
    expect(container.querySelector('[inert]')).toBeNull()
    // The page behind stays usable: its controls still take focus.
    const jump = screen.getByRole('link', { name: 'Jump to method' })
    jump.focus()
    expect(document.activeElement).toBe(jump)

    // "Show me" closes the sheet.
    const panel = sheet
    await type(panel, 'I only have a 9x13 pan.')
    fireEvent.click(await within(panel).findByRole('button', { name: 'Show me' }))
    expect(screen.queryByRole('complementary', { name: 'Recipe chat' })).toBeNull()
    expect(screen.getByRole('button', { name: /Ask about the recipe/ })).toHaveTextContent("Done. I've switched to the 9x13 pan.")
  })
})
