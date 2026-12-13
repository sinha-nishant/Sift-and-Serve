import { useEffect, useState } from 'react'
import { EquipmentIcon } from '../reader/equipmentIcons'
import type { ChatMark, ChatPart } from '../reader/recipe'
import { Segmented } from '../reader/RecipePage'
import { ChatGlyph } from '../reader/chat/ChatGlyph'
import * as copy from '../reader/chat/copy'
import { markAttribute, tileBoxClass, tileClass, tileLabelClass } from '../reader/chat/markClasses'
import { Runs } from '../reader/chat/marks'
import { framesFor, MESSAGE, REPLY, WORDS } from './chatDemoScript'

// Recipe chat, drawn in the site's own styles and components: a Reader on the brownie opens
// "Ask about the recipe" and says they have no sieve; the reply streams in, and the recipe beside
// it changes: the sieve dimmed and struck, a whisk on sage, the sifting Sub-step reworded with the
// changed words in sage, and the toggle on "With my changes". Two panes on a laptop; on a phone the
// recipe comes first and the panel sits under it as the bottom sheet. It loops, with a pause on
// the changed recipe, and a Pause button stops it. When the system asks for less motion it still
// plays, but the message and the reply appear whole, with a slow fade only.
//
// The panel can't run here (it needs the chat's live hooks), so this draws its parts with the
// panel's own classes and copy (`ChatPanel.tsx`, `copy.ts`); the recipe uses the page's mark
// classes and components (`markClasses.ts`, `marks.tsx`, the page's `Segmented`). The script
// and why it is honest are in chatDemoScript.ts.

/** The brownie's suggestion chips, as `chipsFor` builds them from its 2× pan and its notes. */
const CHIPS = ['I only have a 9x13 pan.', "I don't have espresso powder.", "I don't have vanilla bean paste."]

/** The brownie's Special Equipment on the page, then the whisk the chat adds. */
const EQUIPMENT = ['8×8 square pan', 'parchment paper', 'food thermometer', 'sieve', 'cooling rack', 'whisk']
const CHANGED_EQUIPMENT: (ChatMark | null)[] = [null, null, null, 'removed', null, 'added']

const NEEDS = [
  { amount: '¾ tsp', item: 'kosher salt' },
  { amount: '60 g (½ cup)', item: 'all-purpose flour' },
]
const STEP_5 = 'In a separate bowl, mix together the dry ingredients.'
const ORIGINAL_5_1 =
  'If you have a sieve or sifter, sift in the all-purpose flour rather than adding them directly. This helps avoid clumps.'
const CHANGED_5_1: ChatPart[] = [
  { text: 'Use', changed: true },
  { text: ' ' },
  { text: 'the', changed: true },
  { text: ' ' },
  { text: 'whisk', changed: true },
  { text: ' ' },
  { text: 'to', changed: true },
  { text: ' ' },
  { text: 'whisk', changed: true },
  { text: ' the all-purpose flour ' },
  { text: 'so', changed: true },
  { text: ' ' },
  { text: 'there', changed: true },
  { text: ' ' },
  { text: 'are', changed: true },
  { text: ' ' },
  { text: 'no', changed: true },
  { text: ' clumps.' },
]

export const DESCRIPTION =
  "A drawing of Recipe chat on the brownie recipe. A Reader opens “Ask about the recipe” and writes “I don't have a sieve. Can I use a whisk?”. " +
  `The reply appears word by word: “${REPLY}” ` +
  'Then the recipe changes: the sieve is struck through, a whisk is added in sage green, step 5.1 now says to use the whisk, ' +
  'with the changed words in sage, and the Recipe toggle is on “With my changes”.'

function prefersLessMotion(): boolean {
  return typeof globalThis.matchMedia === 'function' && globalThis.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export function ChatDemo() {
  const [reduced] = useState(prefersLessMotion)
  const [frames] = useState(() => framesFor(reduced))
  const [index, setIndex] = useState(0)
  const [playing, setPlaying] = useState(true)
  const frame = frames[index]

  useEffect(() => {
    if (!playing) return
    const next = setTimeout(() => setIndex((i) => (i + 1) % frames.length), frames[index].ms)
    return () => clearTimeout(next)
  }, [playing, index, frames])

  // A quick fade as things come and go; with less motion, a slow one.
  const fade = `transition-opacity ease-in-out ${reduced ? 'duration-[900ms]' : 'duration-300'}`
  const shown = (on: boolean) => `${fade} ${on ? 'opacity-100' : 'opacity-0'}`

  const { phase } = frame
  const sent = phase !== 'intro' && phase !== 'typing'
  const replying = phase === 'streaming' || phase === 'updating' || phase === 'landed'
  const busy = phase === 'thinking' || phase === 'streaming' || phase === 'updating'
  const landed = phase === 'landed'
  const said = WORDS.slice(0, frame.words).join(' ')
  const unsaid = WORDS.slice(frame.words).join(' ')

  return (
    <figure aria-labelledby="chat-demo-description" className="m-0 flex flex-col gap-3">
      <figcaption id="chat-demo-description" className="sr-only">
        {DESCRIPTION}
      </figcaption>
      <div
        inert
        aria-hidden="true"
        data-testid="chat-drawing"
        data-phase={phase}
        data-frame={index}
        className="grid grid-cols-1 gap-4 overflow-hidden rounded-card border border-line bg-card px-4 pt-4 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] md:items-start md:p-6"
      >
        {/* The recipe: Special Equipment, the Recipe toggle and Step 5, as the page draws them. */}
        <div className="flex flex-col gap-2">
          <span className="text-fine font-semibold tracking-wide text-faint uppercase">The brownie recipe</span>
          <div className="flex flex-col gap-4 rounded-field border border-line bg-page p-3">
            <div className="flex flex-col gap-1.5">
              <span className="text-fine font-semibold">Special Equipment</span>
              <ul className="m-0 flex list-none flex-wrap gap-3 p-0">
                {EQUIPMENT.map((name, i) => {
                  const mark = landed ? CHANGED_EQUIPMENT[i] : null
                  const added = CHANGED_EQUIPMENT[i] === 'added'
                  return (
                    <li
                      key={name}
                      {...markAttribute(mark)}
                      data-testid={`tile-${name}`}
                      className={`flex w-16 flex-col items-center gap-1 text-center text-fine leading-tight ${tileClass(mark)} ${
                        added ? shown(landed) : fade
                      }`}
                    >
                      <span
                        className={`flex size-11 items-center justify-center rounded-field border transition-colors [&>svg]:size-7 ${tileBoxClass(mark)}`}
                      >
                        <EquipmentIcon name={name} />
                      </span>
                      <span className={tileLabelClass(mark)}>{name}</span>
                    </li>
                  )
                })}
              </ul>
            </div>
            {/* The toggle shows once the chat has changes; its room is kept so nothing moves. */}
            <div data-testid="toggle" className={`flex flex-wrap items-center justify-between gap-3 ${shown(landed)}`}>
              <span className="text-setting text-muted">Recipe</span>
              <Segmented
                label="Recipe"
                small
                options={[
                  ['original', 'Original'],
                  [
                    'changed',
                    <span key="changed" className="inline-flex items-center gap-1.5">
                      With my changes
                      <span aria-hidden="true" className="size-2 rounded-full bg-sage" />
                    </span>,
                  ],
                ]}
                value={landed ? 'changed' : 'original'}
                choose={() => {}}
              />
            </div>
            <div className="flex gap-3 border-t border-line pt-3">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-full border-[1.5px] border-edge bg-card font-display text-fine font-bold">
                5
              </span>
              <div className="flex min-w-0 flex-col gap-1.5 text-small">
                <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0 text-fine">
                  {NEEDS.map((need) => (
                    <li key={need.item} className="rounded-full border border-tile-line bg-tile px-2.5 py-0.5">
                      <b>{need.amount}</b> {need.item}
                    </li>
                  ))}
                </ul>
                <p className="m-0 leading-snug">{STEP_5}</p>
                <div className="flex gap-1.5 border-l-2 border-line pl-3 text-fine leading-snug">
                  <span className="shrink-0 text-faint tabular-nums">5.1</span>
                  {/* Both wordings share one cell, so the step keeps the taller one's height. */}
                  <span className="grid">
                    <span data-testid="original-5.1" className={`[grid-area:1/1] ${shown(!landed)}`}>
                      {ORIGINAL_5_1}
                    </span>
                    <span data-testid="changed-5.1" className={`[grid-area:1/1] ${shown(landed)}`}>
                      <Runs parts={CHANGED_5_1} />
                    </span>
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* The panel: a bottom sheet on a phone, the side panel on a laptop. */}
        <div className="-mx-4 flex flex-col rounded-t-[20px] border border-b-0 border-line-strong bg-card text-ink shadow-[0_-6px_18px_rgba(29,36,64,0.14)] md:mx-0 md:rounded-card md:border-b md:shadow-[-6px_0_18px_rgba(29,36,64,0.06)]">
          <span className="mx-auto mt-2 h-1 w-10 shrink-0 rounded-full bg-line-strong md:hidden" />
          <div className="flex items-center gap-2 border-b border-line px-4 py-3">
            <ChatGlyph />
            <span className="min-w-0 flex-1 font-display text-[16px] font-bold md:text-[17px]">{copy.TITLE}</span>
            <span className="flex size-9 items-center justify-center rounded-full text-muted">
              <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
                <path d="M6 6l12 12M18 6 6 18" />
              </svg>
            </span>
          </div>

          <div className="flex flex-col gap-4 px-4 py-4 text-[14px] md:text-[15px]">
            <p className="m-0 rounded-xl bg-seg px-3.5 py-2.5 text-ink">
              <b className="font-semibold">{copy.NOT_SAVED[0]}</b> {copy.NOT_SAVED[1]}
            </p>
            {/* First open and the chat share one cell: the panel keeps the taller one's height. */}
            <div className="grid">
              <div data-testid="intro" className={`flex flex-col gap-3 [grid-area:1/1] ${shown(!sent)}`}>
                <p className="m-0 text-muted">{copy.INTRO}</p>
                <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
                  {CHIPS.map((chip) => (
                    <li key={chip} className="min-h-10 rounded-full border border-line-strong bg-card px-3 py-1.5 text-ink">
                      {chip}
                    </li>
                  ))}
                </ul>
              </div>
              <div className={`flex flex-col gap-4 [grid-area:1/1] ${shown(sent)}`}>
                <p className="m-0 max-w-[85%] self-end rounded-2xl rounded-br-md bg-accent-soft px-3.5 py-2 text-ink">{MESSAGE}</p>
                <div className="grid">
                  <p data-testid="thinking" className={`m-0 flex items-center gap-1.5 self-start text-muted [grid-area:1/1] ${shown(phase === 'thinking')}`}>
                    <span className="flex items-center gap-1">
                      <Dot delay="0ms" />
                      <Dot delay="150ms" />
                      <Dot delay="300ms" />
                    </span>
                    <span>{copy.THINKING}</span>
                  </p>
                  <div className={`flex max-w-[92%] flex-col gap-2.5 [grid-area:1/1] ${shown(replying)}`}>
                    {/* The words still to come are laid out unseen, so the reply never reflows. */}
                    <p data-testid="reply" className="m-0 leading-relaxed whitespace-pre-wrap text-ink">
                      <span data-testid="said">{said}</span>
                      {phase === 'streaming' && !reduced && (
                        <span className="relative inline-block w-0">
                          <span data-testid="caret" className="absolute top-0 left-0.5 inline-block h-4 w-1.5 translate-y-0.5 rounded-sm bg-accent motion-safe:animate-pulse" />
                        </span>
                      )}
                      {unsaid && <span className="invisible"> {unsaid}</span>}
                    </p>
                    <div className="grid">
                      <p data-testid="updating" className={`m-0 flex items-center gap-2 text-muted [grid-area:1/1] ${shown(phase === 'updating')}`}>
                        <span className="inline-block size-4 shrink-0 rounded-full border-2 border-sage-soft border-t-sage motion-safe:animate-spin" />
                        {copy.UPDATING}
                      </p>
                      <p
                        data-testid="landed"
                        className={`m-0 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-sage-line bg-sage-soft px-3 py-2 text-ink [grid-area:1/1] ${shown(landed)}`}
                      >
                        <span className="size-2.5 shrink-0 rounded-full bg-sage" />
                        <span className="flex-1">{copy.EDITS_LANDED}</span>
                      </p>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="mt-auto border-t border-line px-4 pt-3 pb-3">
            <div className={`flex items-end gap-2 ${busy ? 'opacity-50' : ''}`}>
              <span
                data-testid="composer"
                className={`flex min-h-11 min-w-0 flex-1 items-center rounded-field border bg-card px-3 text-[16px] md:text-[15px] ${
                  phase === 'typing' ? 'border-accent text-ink' : 'border-line-strong text-faint'
                }`}
              >
                <span className="min-w-0 truncate">{phase === 'typing' ? MESSAGE.slice(0, frame.typed) : copy.PLACEHOLDER}</span>
              </span>
              <span
                className={`flex size-11 shrink-0 items-center justify-center rounded-full bg-accent text-on-accent ${
                  phase === 'typing' ? '' : 'opacity-40'
                }`}
              >
                <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 19V5M5 12l7-7 7 7" />
                </svg>
              </span>
            </div>
            <p className="m-0 mt-2 text-[12px] text-faint md:text-[13px]">{copy.AI_SUGGESTIONS}</p>
          </div>
        </div>
      </div>
      <div className="flex justify-end">
        <button
          type="button"
          aria-label={playing ? 'Pause the chat drawing' : 'Play the chat drawing'}
          onClick={() => setPlaying((p) => !p)}
          className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-full border border-line-strong bg-card px-4 py-1.5 text-small font-semibold text-ink hover:bg-seg"
        >
          {playing ? <PauseIcon /> : <PlayIcon />}
          {playing ? 'Pause' : 'Play'}
        </button>
      </div>
    </figure>
  )
}

function Dot({ delay }: { delay: string }) {
  return <span className="size-2 rounded-full bg-faint motion-safe:animate-bounce" style={{ animationDelay: delay }} />
}

function PauseIcon() {
  return (
    <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
      <path d="M6 4h4v16H6zM14 4h4v16h-4z" />
    </svg>
  )
}

function PlayIcon() {
  return (
    <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
      <path d="M7 4l13 8-13 8z" />
    </svg>
  )
}
