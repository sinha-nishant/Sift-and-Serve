// The site's one button style, for the Admin area and the Reader pages alike: a rounded box
// with the same padding and type everywhere, never underlined (underlines are for links).
// Primary is black; secondary is outlined in the text's own colour, so it suits both the Admin
// area's stone and the Reader pages' cocoa. Inside a card (a bordered box), a button is close to
// the card's full width and centred.

const shape =
  'items-center justify-center gap-2 rounded px-4 py-2 text-center text-sm font-semibold no-underline transition-colors disabled:cursor-not-allowed disabled:opacity-50'
const primary = 'bg-stone-900 text-white hover:bg-stone-700'
const secondary = 'border border-current bg-transparent hover:bg-stone-900/5'
const inCard = 'mx-auto flex w-11/12'

export const buttonClass = `inline-flex ${shape} ${primary}`
export const secondaryButtonClass = `inline-flex ${shape} ${secondary}`
export const cardButtonClass = `${inCard} ${shape} ${primary}`
export const cardSecondaryButtonClass = `${inCard} ${shape} ${secondary}`
