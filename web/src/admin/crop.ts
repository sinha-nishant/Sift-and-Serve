// The crop dialog's square (spec §9), as the upload sends it. react-easy-crop picks the square
// and reports it as percentages of the photo; FastAPI wants the corner as fractions of the
// upright photo's width and height, and the side as a fraction of its shorter edge.

export type Size = { width: number; height: number }

/** react-easy-crop's croppedAreaPercentages: 0 to 100 of the photo's width and height. */
export type AreaPercentages = { x: number; y: number; width: number; height: number }

/** What the upload sends (FastAPI's `Crop`). */
export type CropFractions = { x: number; y: number; size: number }

// Zoomed in 4× the square is a quarter of the shorter edge: about 750 px of a 12 MP phone photo,
// still sharp at the recipe page's size.
export const MAX_ZOOM = 4

const between = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high)

/** The square as the upload sends it, kept inside the photo; null when it can't be worked out
 * (the photo's size isn't known), which FastAPI takes as "the middle square". */
export function toFractions(area: AreaPercentages, photo: Size): CropFractions | null {
  const shorter = Math.min(photo.width, photo.height)
  if (!(shorter > 0) || ![area.x, area.y, area.width].every(Number.isFinite)) return null
  const size = between((area.width / 100) * (photo.width / shorter), 0, 1)
  if (size === 0) return null
  const side = size * shorter
  return {
    x: between(area.x / 100, 0, 1 - side / photo.width),
    y: between(area.y / 100, 0, 1 - side / photo.height),
    size,
  }
}
