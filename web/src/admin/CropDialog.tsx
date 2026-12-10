import { Description, Dialog, DialogBackdrop, DialogPanel, DialogTitle } from '@headlessui/react'
import { useCallback, useEffect, useId, useState } from 'react'
import Cropper, { type MediaSize } from 'react-easy-crop'
import { buttonClass, secondaryButtonClass } from '../buttons'
import { type AreaPercentages, type CropFractions, MAX_ZOOM, type Size, toFractions } from './crop'

// The crop dialog (spec §9): every photo is shown as a rounded square, so before a chosen file
// uploads the Author picks which square of it to keep. react-easy-crop does the dragging,
// pinching, wheel and arrow keys; with objectFit "cover", minZoom 1 and restrictPosition the
// photo always fills the square. "Use photo" uploads the original file with the square's
// fractions (crop.ts); FastAPI cuts it. "Cancel" (or Escape) uploads nothing.
//
// Orientation: react-easy-crop draws an <img>, and browsers apply the EXIF orientation to it by
// default (CSS image-orientation: from-image, also in naturalWidth/Height), as FastAPI's
// exif_transpose does, so the fractions are of the same upright photo. A file the browser can't
// decode (HEIC in Chrome, say) still uploads: FastAPI can read it, and keeps the middle square.

/** Whether this browser can show the file: createImageBitmap, when it has one, decodes it the
 * way an <img> would. The <img>'s own error also counts (see onError below). */
async function decodes(file: File): Promise<boolean> {
  if (typeof createImageBitmap !== 'function') return true
  try {
    const bitmap = await createImageBitmap(file)
    const ok = bitmap.width > 0 && bitmap.height > 0
    bitmap.close()
    return ok
  } catch {
    return false
  }
}

export function CropDialog({
  file,
  onUse,
  onCancel,
  inline = false,
}: {
  file: File
  /** The square to keep, or null to let FastAPI keep the middle (no preview here). */
  onUse: (crop: CropFractions | null) => void
  onCancel: () => void
  /** For design canvases (DialogFrame): no scroll lock, inert page or focus trap. */
  inline?: boolean
}) {
  const zoomId = useId()
  // undefined while decoding, '' when this browser can't show it, else its object URL.
  const [url, setUrl] = useState<string>()
  const [crop, setCrop] = useState({ x: 0, y: 0 })
  const [zoom, setZoom] = useState(1)
  const [natural, setNatural] = useState<Size>()
  const [area, setArea] = useState<AreaPercentages>()
  const measured = useCallback(
    (media: MediaSize) => setNatural({ width: media.naturalWidth, height: media.naturalHeight }),
    [],
  )

  useEffect(() => {
    let cancelled = false
    let objectUrl = ''
    void decodes(file).then((ok) => {
      if (cancelled) return
      if (ok) objectUrl = URL.createObjectURL(file)
      setUrl(objectUrl)
    })
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [file])

  function use() {
    // Before react-easy-crop has measured the photo the square is still the middle one.
    onUse(url && area && natural ? toFractions(area, natural) : null)
  }

  return (
    <Dialog open onClose={onCancel} __demoMode={inline} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-black/60" />
      <div className="fixed inset-0 grid place-items-center overflow-y-auto p-4">
        <DialogPanel className="w-full max-w-sm space-y-4 rounded-card border border-line bg-card p-5 text-sm shadow-lg sm:p-6">
          <DialogTitle as="h2" className="text-base font-semibold">
            Crop the photo
          </DialogTitle>
          {url === undefined && <Description className="text-muted">Loading the photo…</Description>}
          {url === '' && (
            <Description>
              A preview of this photo isn’t available in this browser. It will be cropped to the square in its middle.
            </Description>
          )}
          {url && (
            <>
              <Description className="text-muted">
                Drag the photo, or use the arrow keys, to choose what shows in the square. Pinch, scroll or use
                the slider to zoom.
              </Description>
              <div
                role="group"
                aria-label="Photo in the square"
                className="relative mx-auto aspect-square w-full max-w-80 overflow-hidden rounded-card bg-photo"
              >
                <Cropper
                  image={url}
                  crop={crop}
                  zoom={zoom}
                  aspect={1}
                  cropShape="rect"
                  objectFit="cover"
                  minZoom={1}
                  maxZoom={MAX_ZOOM}
                  restrictPosition
                  showGrid={false}
                  onCropChange={setCrop}
                  onZoomChange={setZoom}
                  onMediaLoaded={measured}
                  // croppedAreaPercentages: of the photo as drawn, so of the upright photo.
                  onCropComplete={setArea}
                  mediaProps={{ onError: () => setUrl('') }}
                  cropperProps={{ 'aria-label': 'The square to keep' }}
                  // The square is the whole frame, so no shading around it.
                  style={{ cropAreaStyle: { border: 'none', boxShadow: 'none' } }}
                />
              </div>
              <div>
                <label htmlFor={zoomId} className="block font-medium">
                  Zoom
                </label>
                <input
                  id={zoomId}
                  type="range"
                  min={1}
                  max={MAX_ZOOM}
                  step={0.01}
                  value={zoom}
                  onChange={(event) => setZoom(Number(event.target.value))}
                  className="mt-1 block w-full accent-accent"
                />
              </div>
            </>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className={secondaryButtonClass} onClick={onCancel}>
              Cancel
            </button>
            <button type="button" className={buttonClass} disabled={url === undefined} onClick={use}>
              Use photo
            </button>
          </div>
        </DialogPanel>
      </div>
    </Dialog>
  )
}
