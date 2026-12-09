// The site's one button style, for the Admin area and the Reader pages alike: a pill with the
// same padding and type everywhere, never underlined (underlines are for links). Primary is the
// accent green; secondary sits on the card colour with a quiet outline. Inside a card (a bordered
// box), a button is close to the card's full width and centred. Colours come from index.css, so
// both follow dark mode.

const shape =
  'items-center justify-center gap-2 rounded-full px-5 py-2.5 min-h-10 text-center text-sm font-semibold no-underline transition-colors disabled:cursor-not-allowed disabled:opacity-50'
const primary = 'bg-accent text-on-accent hover:bg-accent-hover hover:text-on-accent'
const secondary = 'border border-line-strong bg-card text-ink hover:border-edge'
const inCard = 'mx-auto flex w-11/12'

export const buttonClass = `inline-flex ${shape} ${primary}`
export const secondaryButtonClass = `inline-flex ${shape} ${secondary}`
export const cardButtonClass = `${inCard} ${shape} ${primary}`
export const cardSecondaryButtonClass = `${inCard} ${shape} ${secondary}`

// A round icon-only button (the pencil that opens an editor), from the Claude Design reference:
// muted until hovered, 40 px to tap. Its aria-label and title say what it does.
export const iconButtonClass =
  'inline-flex size-10 shrink-0 items-center justify-center rounded-full text-muted transition-colors hover:bg-line hover:text-ink disabled:cursor-not-allowed disabled:opacity-50'
