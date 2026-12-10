// The site's shared boxes, beside buttons.ts: a Kitchen panel, a Reader card and a text field.
// Corners and colours come from index.css (rounded-card, rounded-field, the colour tokens).

/** A panel on the Kitchen pages (Review, Issues, Photo, Compare versions…). */
export const panelClass = 'rounded-card border border-line bg-card p-6 sm:px-8 sm:py-7'

/** A card on the Reader's recipe page (Equipment, Ingredients, Method). */
export const readerCardClass = 'rounded-card border border-line bg-card p-5 sm:p-7'

/** A text input or textarea, full width under its label. */
export const inputClass = 'mt-1 block w-full rounded-field border border-line-strong bg-card px-3 py-2'
