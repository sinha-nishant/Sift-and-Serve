import type { SupabaseClient } from '@supabase/supabase-js'
import { fireEvent, screen, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { useEffect } from 'react'
import type { CropperProps } from 'react-easy-crop'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { PhotoStep } from './PhotoStep'
import { formatBytes } from './photos'
import { StorageUsed } from './StorageUsed'

// Photos (#52, spec §9): the Author adds or replaces a Recipe's photo in Photo & publish, cropping
// it to a square first, and the Admin area shows Storage used. FastAPI is a fake, and so is the
// browser's decoding (jsdom has none): a 4000 × 3000 photo unless a test says otherwise.
//
// jsdom can't lay out react-easy-crop, so it is a stand-in that does what it reports: the photo
// (4000 × 3000) loads, and the square is the largest one in the middle at the current zoom.
vi.mock('react-easy-crop', () => ({ default: FakeCropper }))

function FakeCropper({ image, zoom, onMediaLoaded, onCropComplete, mediaProps }: Partial<CropperProps>) {
  useEffect(() => {
    onMediaLoaded?.({ width: 400, height: 300, naturalWidth: 4000, naturalHeight: 3000 })
  }, [onMediaLoaded])
  useEffect(() => {
    const side = 3000 / zoom!
    const area = { x: ((4000 - side) / 2 / 4000) * 100, y: ((3000 - side) / 2 / 3000) * 100 }
    const percentages = { ...area, width: (side / 4000) * 100, height: (side / 3000) * 100 }
    onCropComplete?.(percentages, { x: 0, y: 0, width: side, height: side })
  }, [zoom, onCropComplete])
  return <img src={image} alt="" {...(mediaProps as object)} />
}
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

function decodesAs(size: { width: number; height: number } | 'undecodable') {
  vi.stubGlobal(
    'createImageBitmap',
    vi.fn(() =>
      size === 'undecodable'
        ? Promise.reject(new DOMException('The source image could not be decoded.', 'InvalidStateError'))
        : Promise.resolve({ ...size, close: () => {} }),
    ),
  )
}

beforeEach(() => {
  decodesAs({ width: 4000, height: 3000 })
  URL.createObjectURL = vi.fn(() => 'blob:photo')
  URL.revokeObjectURL = vi.fn()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const dialog = () => within(screen.getByRole('dialog', { name: 'Crop the photo' }))

async function usePhoto() {
  const crop = await screen.findByRole('dialog', { name: 'Crop the photo' })
  await within(crop).findByRole('group', { name: 'Photo in the square' })
  fireEvent.click(within(crop).getByRole('button', { name: 'Use photo' }))
}

function query(fetch: ReturnType<typeof stubFetch>, call: number) {
  const [url] = fetch.mock.calls[call] as [string]
  return Object.fromEntries(new URL(url, 'https://test').searchParams)
}

test('the Author crops a chosen photo to a square, and "Use photo" uploads it with the crop', async () => {
  const fetch = stubFetch(Response.json({ photo: null }), Response.json({ photo: PHOTO }))
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)

  expect(await screen.findByText(/No photo yet/)).toBeInTheDocument()
  expect(screen.getByText(/crop it to a square/)).toBeInTheDocument()
  const file = new File(['jpeg bytes'], 'brownies.heic', { type: 'image/heic' })
  choose(file)
  await usePhoto()

  expect(await screen.findByRole('img', { name: 'Photo of Brownies' })).toHaveAttribute('src', PHOTO.small)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.getByLabelText('Replace photo')).toBeInTheDocument()
  const [url, init] = fetch.mock.calls[1] as [string, RequestInit]
  expect(url.split('?')[0]).toBe(`${BASE_PATH}/api/admin/recipes/7/photo`)
  // Untouched, it is the largest square in the middle of the 4000 × 3000 photo.
  expect(query(fetch, 1)).toEqual({ x: '0.125', y: '0', size: '1' })
  expect(init.method).toBe('PUT')
  expect(init.body).toBe(file)
  expect(new Headers(init.headers).get('Content-Type')).toBe('image/heic')
  expect(new Headers(init.headers).get('Authorization')).toBe('Bearer aal2-token')
})

test('a new photo replaces the one shown', async () => {
  stubFetch(Response.json({ photo: PHOTO }), Response.json({ photo: NEW_PHOTO }))
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)

  expect(await screen.findByRole('img', { name: 'Photo of Brownies' })).toHaveAttribute('src', PHOTO.small)
  choose(new File(['png'], 'b.png', { type: 'image/png' }))
  await usePhoto()

  expect(await screen.findByRole('img', { name: 'Photo of Brownies' })).toHaveAttribute('src', NEW_PHOTO.small)
})

test('a photo over 20 MB is refused without uploading it', async () => {
  const fetch = stubFetch(Response.json({ photo: null }))
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)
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
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)
  await screen.findByText(/No photo yet/)

  decodesAs('undecodable')
  choose(new File(['gif'], 'a.gif', { type: 'image/gif' }))
  expect(await dialogText()).toMatch(/preview of this photo isn’t available/)
  fireEvent.click(dialog().getByRole('button', { name: 'Use photo' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Pick a JPEG, PNG, WebP or HEIC')
})

async function dialogText() {
  const crop = await screen.findByRole('dialog', { name: 'Crop the photo' })
  await within(crop).findByText(/isn’t available|Drag the photo/)
  return crop.textContent
}

test('zooming in chooses a smaller square of the photo', async () => {
  const fetch = stubFetch(Response.json({ photo: null }), Response.json({ photo: PHOTO }))
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)
  await screen.findByText(/No photo yet/)
  choose(new File(['jpeg'], 'a.jpg', { type: 'image/jpeg' }))
  await screen.findByRole('group', { name: 'Photo in the square' })

  fireEvent.change(dialog().getByLabelText('Zoom'), { target: { value: '2' } })
  fireEvent.click(dialog().getByRole('button', { name: 'Use photo' }))

  await screen.findByRole('img', { name: 'Photo of Brownies' })
  // Half the shorter edge, in the middle: 1500 px from (1250, 750).
  const crop = query(fetch, 1)
  expect(Number(crop.size)).toBe(0.5)
  expect(Number(crop.x)).toBeCloseTo(1250 / 4000)
  expect(Number(crop.y)).toBeCloseTo(0.25)
})

test('Cancel, or Escape, uploads nothing', async () => {
  const fetch = stubFetch(Response.json({ photo: PHOTO }))
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)
  await screen.findByRole('img', { name: 'Photo of Brownies' })

  choose(new File(['jpeg'], 'a.jpg', { type: 'image/jpeg' }))
  await screen.findByRole('group', { name: 'Photo in the square' })
  fireEvent.click(dialog().getByRole('button', { name: 'Cancel' }))
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

  choose(new File(['jpeg'], 'a.jpg', { type: 'image/jpeg' }))
  await screen.findByRole('group', { name: 'Photo in the square' })
  fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

  expect(fetch).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('img', { name: 'Photo of Brownies' })).toHaveAttribute('src', PHOTO.small)
})

test('a photo this browser cannot preview is cropped to its middle', async () => {
  decodesAs('undecodable')
  const fetch = stubFetch(Response.json({ photo: null }), Response.json({ photo: PHOTO }))
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)
  await screen.findByText(/No photo yet/)

  choose(new File(['heic'], 'a.heic', { type: 'image/heic' }))
  expect(await dialogText()).toMatch(/It will be cropped to the square in its middle/)
  fireEvent.click(dialog().getByRole('button', { name: 'Use photo' }))

  await screen.findByRole('img', { name: 'Photo of Brownies' })
  expect(query(fetch, 1)).toEqual({})
})

test('a photo the browser fails to draw is also cropped to its middle', async () => {
  const fetch = stubFetch(Response.json({ photo: null }), Response.json({ photo: PHOTO }))
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)
  await screen.findByText(/No photo yet/)

  choose(new File(['heic'], 'a.heic', { type: 'image/heic' }))
  const frame = await screen.findByRole('group', { name: 'Photo in the square' })
  fireEvent.error(frame.querySelector('img')!)
  expect(await dialogText()).toMatch(/It will be cropped to the square in its middle/)
  fireEvent.click(dialog().getByRole('button', { name: 'Use photo' }))

  await screen.findByRole('img', { name: 'Photo of Brownies' })
  expect(query(fetch, 1)).toEqual({})
})

test('a published Recipe shows its photo without an upload', async () => {
  stubFetch(Response.json({ photo: PHOTO }))
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable={false} />)

  expect(await screen.findByRole('img', { name: 'Photo of Brownies' })).toBeInTheDocument()
  expect(screen.queryByLabelText(/photo/i, { selector: 'input' })).not.toBeInTheDocument()
})

test('the Admin area shows Storage used', async () => {
  stubFetch(Response.json({ used_bytes: 12_400_000, limit_bytes: 1024 ** 3, warn: false }))
  renderWithQuery(<StorageUsed supabase={supabase} />)

  expect(await screen.findByText('Storage used: 12 MB of 1 GB')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('it warns from 80% of 1 GB', async () => {
  stubFetch(Response.json({ used_bytes: 0.85 * 1024 ** 3, limit_bytes: 1024 ** 3, warn: true }))
  renderWithQuery(<StorageUsed supabase={supabase} />)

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
  renderWithQuery(<PhotoStep supabase={supabase} id="7" title="Brownies" editable />)

  expect(await screen.findByRole('alert')).toHaveTextContent("Can't reach the database")
  expect(screen.getByLabelText('Add a photo')).toBeInTheDocument()
})
