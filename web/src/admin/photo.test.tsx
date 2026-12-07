import type { SupabaseClient } from '@supabase/supabase-js'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { PhotoStep } from './PhotoStep'
import { formatBytes } from './photos'
import { StorageUsed } from './StorageUsed'

// Photos (#52, spec §9): the Author adds or replaces a Recipe's photo in Photo & publish, and the
// Admin area shows Storage used. FastAPI is a fake.
const supabase = {
  auth: {
    getSession: () => Promise.resolve({ data: { session: { access_token: 'aal2-token' } }, error: null }),
  },
} as unknown as SupabaseClient

const PHOTO = { large: 'https://cdn.test/photos/a-1600.webp', small: 'https://cdn.test/photos/a-600.webp' }
const NEW_PHOTO = { large: 'https://cdn.test/photos/b-1600.webp', small: 'https://cdn.test/photos/b-600.webp' }

function stubFetch(...responses: Response[]) {
  const fetch = vi.fn((..._args: unknown[]) => Promise.resolve(responses.shift()!))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function choose(file: File) {
  fireEvent.change(screen.getByLabelText(/photo/i, { selector: 'input' }), { target: { files: [file] } })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

test('the Author adds a photo to a draft, which uploads at once', async () => {
  const fetch = stubFetch(Response.json({ photo: null }), Response.json({ photo: PHOTO }))
  render(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)

  expect(await screen.findByText(/No photo yet/)).toBeInTheDocument()
  const file = new File(['jpeg bytes'], 'brownies.heic', { type: 'image/heic' })
  choose(file)

  expect(await screen.findByRole('img', { name: 'Photo of Brownies' })).toHaveAttribute('src', PHOTO.small)
  expect(screen.getByLabelText('Replace photo')).toBeInTheDocument()
  const [url, init] = fetch.mock.calls[1] as [string, RequestInit]
  expect(url).toBe(`${BASE_PATH}/api/admin/recipes/7/photo`)
  expect(init.method).toBe('PUT')
  expect(init.body).toBe(file)
  expect(new Headers(init.headers).get('Content-Type')).toBe('image/heic')
  expect(new Headers(init.headers).get('Authorization')).toBe('Bearer aal2-token')
})

test('a new photo replaces the one shown', async () => {
  stubFetch(Response.json({ photo: PHOTO }), Response.json({ photo: NEW_PHOTO }))
  render(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)

  expect(await screen.findByRole('img', { name: 'Photo of Brownies' })).toHaveAttribute('src', PHOTO.small)
  choose(new File(['png'], 'b.png', { type: 'image/png' }))

  expect(await screen.findByRole('img', { name: 'Photo of Brownies' })).toHaveAttribute('src', NEW_PHOTO.small)
})

test('a photo over 20 MB is refused without uploading it', async () => {
  const fetch = stubFetch(Response.json({ photo: null }))
  render(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)
  await screen.findByText(/No photo yet/)

  const huge = new File(['x'], 'huge.jpg', { type: 'image/jpeg' })
  Object.defineProperty(huge, 'size', { value: 20 * 1024 * 1024 + 1 })
  choose(huge)

  expect(await screen.findByRole('alert')).toHaveTextContent('over 20 MB')
  expect(fetch).toHaveBeenCalledTimes(1)
})

test('what FastAPI refuses is shown', async () => {
  stubFetch(
    Response.json({ photo: null }),
    Response.json({ detail: "That file isn't a photo we can use. Pick a JPEG, PNG, WebP or HEIC." }, { status: 422 }),
  )
  render(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)
  await screen.findByText(/No photo yet/)

  choose(new File(['gif'], 'a.gif', { type: 'image/gif' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Pick a JPEG, PNG, WebP or HEIC')
})

test('a published Recipe shows its photo without an upload', async () => {
  stubFetch(Response.json({ photo: PHOTO }))
  render(<PhotoStep supabase={supabase} id="7" title="Brownies" editable={false} />)

  expect(await screen.findByRole('img', { name: 'Photo of Brownies' })).toBeInTheDocument()
  expect(screen.queryByLabelText(/photo/i, { selector: 'input' })).not.toBeInTheDocument()
})

test('the Admin area shows Storage used', async () => {
  stubFetch(Response.json({ used_bytes: 12_400_000, limit_bytes: 1024 ** 3, warn: false }))
  render(<StorageUsed supabase={supabase} />)

  expect(await screen.findByText('Storage used: 12 MB of 1 GB')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('it warns from 80% of 1 GB', async () => {
  stubFetch(Response.json({ used_bytes: 0.85 * 1024 ** 3, limit_bytes: 1024 ** 3, warn: true }))
  render(<StorageUsed supabase={supabase} />)

  expect(await screen.findByRole('alert')).toHaveTextContent('over 80%')
})

test('sizes read as bytes, KB, MB and GB', () => {
  expect(formatBytes(0)).toBe('0 bytes')
  expect(formatBytes(360 * 1024)).toBe('360 KB')
  expect(formatBytes(1.5 * 1024 * 1024)).toBe('1.5 MB')
  expect(formatBytes(1024 ** 3)).toBe('1 GB')
})

test('if the current photo cannot be loaded, the Author can still add one', async () => {
  stubFetch(Response.json({ detail: "Can't reach the database. Try again shortly." }, { status: 503 }))
  render(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)

  expect(await screen.findByRole('alert')).toHaveTextContent("Can't reach the database")
  expect(screen.getByLabelText('Add a photo')).toBeInTheDocument()
})
