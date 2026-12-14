import { panelClass } from '../surfaces'
import type { SupabaseClient } from '@supabase/supabase-js'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useState } from 'react'
import { queryKeys } from '../queryKeys'
import type { CropFractions } from './crop'
import { CropDialog } from './CropDialog'
import { ACCEPT, fetchPhoto, MAX_PHOTO_BYTES, type Photo, TOO_LARGE, uploadPhoto } from './photos'
import { errorMessage } from './signIn'
import { ErrorText } from './ui'

// The photo half of Photo & publish (spec §6, §9): optional, one per Recipe. Choosing a file
// opens the crop dialog, and "Use photo" uploads it with the square to keep; a new one replaces
// the old (whose files are kept, for Versions). The preview is the 600 px file, as on the home
// page's cards, and is square like them.
//
// `onBusy` says why Publish must wait ('' when it needn't): Publish while the dialog is open or
// the upload is on its way would make the Recipe live without the photo the Author just chose.
export function PhotoStep({
  supabase,
  id,
  title,
  editable,
  onBusy,
}: {
  supabase: SupabaseClient
  id: string
  title: string
  // False for a published Recipe with no pending changes: Edit first, and the new photo stays a
  // pending change until Publish changes (spec §7).
  editable: boolean
  onBusy?: (reason: string) => void
}) {
  const queryClient = useQueryClient()
  const current = useQuery({ queryKey: queryKeys.photo(id), queryFn: () => fetchPhoto(supabase, id) })
  const photo: Photo | null | undefined = current.data
  // "Use photo": the upload, which replaces the Recipe's photo once it answers.
  const upload = useMutation({
    mutationFn: ({ file, crop }: { file: File; crop: CropFractions | null }) => uploadPhoto(supabase, id, file, crop),
    onSuccess: (uploaded) => queryClient.setQueryData<Photo | null>(queryKeys.photo(id), uploaded),
  })
  const uploading = upload.isPending
  // A photo too large to upload, said as it is chosen.
  const [chosenError, setError] = useState('')
  // A problem with the chosen photo or its upload, else with loading the current one.
  const failed = upload.error ?? current.error
  const error = chosenError || (failed ? errorMessage(failed) : '')
  // The chosen file while the crop dialog is open.
  const [cropping, setCropping] = useState<File | null>(null)

  const busy = cropping
    ? 'Finish cropping the photo first.'
    : uploading
      ? 'Wait for the photo to finish uploading.'
      : ''
  useEffect(() => onBusy?.(busy), [onBusy, busy])
  useEffect(() => () => onBusy?.(''), [onBusy])

  function choose(file: File) {
    upload.reset()
    // Too large to upload: said at once rather than after cropping.
    if (file.size > MAX_PHOTO_BYTES) {
      setError(TOO_LARGE)
      return
    }
    setError('')
    setCropping(file)
  }

  function use(file: File, crop: CropFractions | null) {
    setCropping(null)
    setError('')
    upload.mutate({ file, crop })
  }

  return (
    <>
      <PhotoStepView
        title={title}
        editable={editable}
        photo={photo}
        uploading={uploading}
        error={error}
        onChoose={choose}
      />
      {cropping && (
        <CropDialog
          file={cropping}
          onUse={(crop) => use(cropping, crop)}
          onCancel={() => setCropping(null)}
        />
      )}
    </>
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
  /** A file was picked: next, the crop dialog. */
  onChoose: (file: File) => void
}

/** A Recipe's photo, with Add or Replace. Optional: a Recipe publishes without one. */
export function PhotoStepView({ title, editable, photo, uploading, error, onChoose }: PhotoStepViewProps) {
  const inputId = useId()
  return (
    <section aria-label="Photo" className={`space-y-3 ${panelClass} text-sm`}>
      <h2 className="text-base font-semibold">Photo</h2>
      {photo === undefined && !error && <p className="text-muted">Loading…</p>}
      {photo && (
        <img
          src={photo.small}
          alt={`Photo of ${title}`}
          className="aspect-square w-full max-w-64 rounded-card bg-photo object-cover"
        />
      )}
      {photo === null && <p className="text-muted">No photo yet. A Recipe can be published without one.</p>}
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
            className="mt-1 block w-full text-sm file:mr-3 file:rounded file:border-0 file:bg-ink file:px-4 file:py-2 file:text-sm file:font-semibold file:text-page hover:file:bg-ink"
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = ''
              if (file) onChoose(file)
            }}
          />
          <p className="mt-1 text-muted">
            {uploading ? 'Uploading…' : 'JPEG, PNG, WebP or HEIC, up to 20 MB. You’ll crop it to a square.'}
          </p>
        </div>
      )}
      <ErrorText error={error} />
    </section>
  )
}
