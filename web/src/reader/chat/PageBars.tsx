// The Recipe page's chat bars (spec-reader-chat §3.8, §3.9; the canvas's ChatPageBars board), at
// the top of the recipe: the sage return-visit bar, and the neutral Republish bar, which replaces
// it when both apply.

const RETURN_TITLE = 'You have changes from a chat.'
const RETURN_TEXT = 'Changes and additions are in sage green.'
const OPEN_CHAT = 'Open the chat'
const START_OVER_UPDATED = 'Start over on the updated recipe'
const republished = (day: string) =>
  `The Author updated this recipe on ${day}, after your chat. Your changes are on the recipe as it was then.`

const linkClass = 'cursor-pointer border-0 bg-transparent p-0 font-semibold underline underline-offset-2'

export function PageBars({
  returning,
  republishedOn,
  onOpenChat,
  onStartOver,
}: {
  /** A return visit flipped the page "With my changes". */
  returning: boolean
  /** The live Version's date when it is newer than the chat's. */
  republishedOn: string | undefined
  onOpenChat: () => void
  onStartOver: () => void
}) {
  if (republishedOn) {
    return (
      <section
        aria-label="Recipe updated"
        className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl border border-line-strong bg-card px-4 py-3 text-small text-ink"
      >
        <p className="min-w-[240px] flex-1">{republished(republishedOn)}</p>
        <button
          type="button"
          onClick={onStartOver}
          className="min-h-10 cursor-pointer rounded-full border border-line-strong bg-card px-4 py-1.5 font-semibold text-ink hover:bg-seg"
        >
          {START_OVER_UPDATED}
        </button>
        <button type="button" onClick={onOpenChat} className={`${linkClass} text-accent`}>
          {OPEN_CHAT}
        </button>
      </section>
    )
  }
  if (!returning) return null
  return (
    <section
      aria-label="Changes from a chat"
      className="mb-6 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl border border-sage-line bg-sage-soft px-4 py-3 text-small text-ink"
    >
      <span aria-hidden="true" className="size-2.5 shrink-0 rounded-full bg-sage" />
      <p className="min-w-[200px] flex-1">
        <b className="font-semibold">{RETURN_TITLE}</b> {RETURN_TEXT}
      </p>
      <button type="button" onClick={onOpenChat} className={`${linkClass} text-sage`}>
        {OPEN_CHAT}
      </button>
    </section>
  )
}
