import { useEffect, useState } from 'react'
import { CropDialog, DialogFrame } from 'recipes-web'
import { PHOTO_URL, noop } from '../samples'

// CropDialog takes the chosen File. samples.PHOTO_URL is an SVG, which createImageBitmap can't
// decode, so it is drawn onto a canvas first and handed over as the PNG a camera would give.
function usePhotoFile(): File | undefined {
  const [file, setFile] = useState<File>()
  useEffect(() => {
    const image = new Image()
    image.onload = () => {
      const canvas = document.createElement('canvas')
      canvas.width = image.naturalWidth || 600
      canvas.height = image.naturalHeight || 400
      canvas.getContext('2d')?.drawImage(image, 0, 0, canvas.width, canvas.height)
      canvas.toBlob((blob) => blob && setFile(new File([blob], 'pao-de-queijo.png', { type: 'image/png' })), 'image/png')
    }
    image.src = PHOTO_URL
  }, [])
  return file
}

export const Cropping = () => {
  const file = usePhotoFile()
  return <DialogFrame height={640}>{file && <CropDialog inline file={file} onUse={noop} onCancel={noop} />}</DialogFrame>
}

// A file this browser can't show (HEIC in Chrome, say): it uploads, and the middle square is kept.
const UNREADABLE = new File([new Uint8Array([0, 1, 2, 3])], 'IMG_2041.HEIC', { type: 'image/heic' })
export const NoPreview = () => (
  <DialogFrame height={360}>
    <CropDialog inline file={UNREADABLE} onUse={noop} onCancel={noop} />
  </DialogFrame>
)
