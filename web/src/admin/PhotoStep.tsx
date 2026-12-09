import type { SupabaseClient } from '@supabase/supabase-js'
import { useEffect, useId, useState } from 'react'
import { ACCEPT, fetchPhoto, type Photo, uploadPhoto } from './photos'
import { errorMessage } from './signIn'
import { ErrorText } from './ui'

// The photo half of Photo & publish (spec §6, §9): optional, one per Recipe. Choosing a file
// uploads it at once; a new one replaces the old (whose files are kept, for Milestones). The
// preview is the 600 px file, as on the home page's cards.
export function PhotoStep({
  supabase,
  id,
  title,
  editable,
}: {
  supabase: SupabaseClient
  id: string
  title: string
  // False for a published Recipe with no pending changes: Edit first, and the new photo stays a
  // pending change until Publish changes (spec §7).
  editable: boolean
}) {
  const [photo, setPhoto] = useState<Photo | null>()
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    fetchPhoto(supabase, id).then(
      (current) => !cancelled && setPhoto(current),
      (err: unknown) => !cancelled && setError(errorMessage(err)),
    )
    return () => {
      cancelled = true
    }
  }, [supabase, id])

  async function upload(file: File) {
    setUploading(true)
    setError('')
    try {
      setPhoto(await uploadPhoto(supabase, id, file))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setUploading(false)
    }
  }

  return (
    <PhotoStepView
      title={title}
      editable={editable}
      photo={photo}
      uploading={uploading}
      error={error}
      onUpload={(file) => void upload(file)}
    />
  )
}

export type PhotoStepViewProps = {
  title: string
  /** False for a published Recipe with no pending changes. */
  editable: boolean
  /** undefined while loading, null when the Recipe has none. */
  photo: Photo | null | undefined
  uploading: boolean
  error: string
  onUpload: (file: File) => void
}

/** A Recipe's photo, with Add or Replace. Optional: a Recipe publishes without one. */
export function PhotoStepView({ title, editable, photo, uploading, error, onUpload }: PhotoStepViewProps) {
  const inputId = useId()
  return (
    <section aria-label="Photo" className="space-y-3 rounded border border-stone-200 p-4 text-sm">
      <h2 className="text-base font-semibold">Photo</h2>
      {photo === undefined && !error && <p className="text-stone-600">Loading…</p>}
      {photo && (
        <img
          src={photo.small}
          alt={`Photo of ${title}`}
          className="max-h-64 w-auto max-w-full rounded bg-stone-100"
        />
      )}
      {photo === null && <p className="text-stone-600">No photo yet. A Recipe can be published without one.</p>}
      {editable && (photo !== undefined || error) && (
        <div>
          <label htmlFor={inputId} className="block font-medium">
            {photo ? 'Replace photo' : 'Add a photo'}
          </label>
          <input
            id={inputId}
            type="file"
            accept={ACCEPT}
            disabled={uploading}
            className="mt-1 block w-full text-sm file:mr-3 file:rounded file:border-0 file:bg-stone-900 file:px-4 file:py-2 file:text-sm file:font-semibold file:text-white hover:file:bg-stone-700"
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = ''
              if (file) onUpload(file)
            }}
          />
          <p className="mt-1 text-stone-600">
            {uploading ? 'Uploading…' : 'JPEG, PNG, WebP or HEIC, up to 20 MB. Never cropped.'}
          </p>
        </div>
      )}
      <ErrorText error={error} />
    </section>
  )
}
