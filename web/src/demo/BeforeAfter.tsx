import { useEffect, useState } from 'react'
import { LEVELS as LEVEL_NAMES } from '../reader/recipe'

// What a demo run turns a pasted recipe into, drawn in the site's own styles: the pasted text on
// the left, the recipe it becomes on the right. The right side fades from Level to Level until the
// Reader picks one (or stays on Beginner when they've asked their system for less motion). Above
// it, each Level's line from the recipe page's Level picker, the one on screen picked out.

const pasted = `Fudgy brownies

170g butter
250g sugar
2 eggs
65g cocoa
95g flour

Melt the butter, then stir in the sugar.
Beat in the eggs one at a time. Fold in
the cocoa and flour. Bake at 175C for
25 min.`

type Chip = { amount: string; name: string }

const chips: Chip[][] = [
  [
    { amount: '170 g', name: 'butter' },
    { amount: '250 g', name: 'sugar' },
  ],
  [{ amount: '2', name: 'eggs' }],
  [
    { amount: '65 g', name: 'cocoa' },
    { amount: '95 g', name: 'flour' },
  ],
  [],
]

type Level = { name: string; steps: { text: string; tip?: string }[] }

export const LEVELS: Level[] = [
  {
    name: 'Beginner',
    steps: [
      {
        text: 'Melt the butter over low heat until just liquid, about 3 minutes, then stir in the sugar.',
        tip: 'Tip: take it off the heat before it bubbles, or the brownies turn greasy.',
      },
      { text: 'Beat in the eggs one at a time, until each one disappears before you add the next.' },
      {
        text: 'Fold in the cocoa and flour with a spatula, just until no dry streaks are left.',
        tip: 'Tip: stop as soon as the flour disappears. More mixing makes them cakey.',
      },
      { text: 'Bake at 175°C for 25 minutes, until the edges are set and the middle still wobbles a little.' },
    ],
  },
  {
    name: 'Hobbyist',
    steps: [
      { text: 'Melt the butter, then stir in the sugar.' },
      { text: 'Beat in the eggs one at a time.' },
      { text: 'Fold in the cocoa and flour.' },
      { text: 'Bake at 175°C for 25 minutes.' },
    ],
  },
  {
    name: 'Expert',
    steps: [
      { text: 'Melt butter; stir in sugar.' },
      { text: 'Beat in eggs.' },
      { text: 'Fold in cocoa and flour.' },
      { text: 'Bake 175°C, 25 min.' },
    ],
  },
]

/** How long each Level stays on screen, and how long it takes to fade out (and the next in). */
export const LEVEL_MS = 6000
export const FADE_MS = 1200

function prefersLessMotion() {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true
}

export function BeforeAfter() {
  const [level, setLevel] = useState(0)
  const [playing, setPlaying] = useState(() => !prefersLessMotion())
  const [shown, setShown] = useState(true)

  // Hold, fade out, switch Level, fade back in; then the next round.
  useEffect(() => {
    if (!playing) return
    let swap: ReturnType<typeof setTimeout>
    const hold = setTimeout(() => {
      setShown(false)
      swap = setTimeout(() => {
        setLevel((l) => (l + 1) % LEVELS.length)
        setShown(true)
      }, FADE_MS)
    }, LEVEL_MS)
    return () => {
      clearTimeout(hold)
      clearTimeout(swap)
    }
  }, [playing, level])

  return (
    <figure data-tour="demo-before-after" className="m-0 flex flex-col gap-3">
      <div className="grid gap-4 rounded-card border border-line bg-card p-4 sm:grid-cols-[1fr_auto_1.3fr] sm:items-center sm:p-6">
        <div aria-hidden="true" className="flex flex-col gap-2">
          <span className="text-fine font-semibold tracking-wide text-faint uppercase">Before: what you paste</span>
          <pre className="m-0 rounded-field border border-line bg-page p-3 font-mono text-fine leading-relaxed whitespace-pre-wrap text-muted">
            {pasted}
          </pre>
        </div>
        <svg aria-hidden="true" width="28" height="28" viewBox="0 0 24 24" fill="none" className="mx-auto rotate-90 stroke-accent sm:rotate-0" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M5 12h14M13 6l6 6-6 6" />
        </svg>
        <div className="flex flex-col gap-2">
          <span aria-hidden="true" className="text-fine font-semibold tracking-wide text-faint uppercase">
            After: the recipe it becomes
          </span>
          <div className="flex flex-col gap-1 rounded-field bg-seg px-3 py-2.5 text-small leading-snug text-muted">
            <p className="m-0">The same recipe, at three expertise levels.</p>
            {LEVEL_NAMES.map(([, name, about], i) => (
              <p key={name} className={`m-0 transition-colors duration-[1200ms] ${i === level ? 'text-ink' : 'text-faint'}`}>
                <b>{name}:</b> {about}
              </p>
            ))}
          </div>
          <div
            data-testid="after"
            style={{ transitionDuration: `${FADE_MS}ms` }}
            className={`flex flex-col gap-3 rounded-field border border-line bg-page p-3 transition-opacity ease-in-out ${shown ? 'opacity-100' : 'opacity-0'}`}
          >
            <div role="group" aria-label="Level" className="flex gap-1 rounded-field bg-seg p-1 text-fine">
              {LEVELS.map((l, i) => (
                <button
                  key={l.name}
                  type="button"
                  aria-pressed={i === level}
                  onClick={() => {
                    setLevel(i)
                    setPlaying(false)
                    setShown(true)
                  }}
                  className={`flex-1 cursor-pointer rounded-field border-0 py-1.5 text-center ${
                    i === level ? 'bg-card font-semibold text-ink shadow-sm' : 'bg-transparent text-muted'
                  }`}
                >
                  {l.name}
                </button>
              ))}
            </div>
            {/* Every Level's steps share one cell, so the box keeps the tallest one's height and the
                page below doesn't jump as it fades from Level to Level. */}
            <div className="grid">
              {LEVELS.map((l, li) => (
                <ol
                  key={l.name}
                  aria-hidden={li !== level}
                  className={`m-0 flex list-none flex-col gap-3 p-0 [grid-area:1/1] ${li === level ? '' : 'invisible'}`}
                >
                  {l.steps.map((step, i) => (
                    <li key={i} className="flex gap-3">
                      <span aria-hidden="true" className="flex size-8 shrink-0 items-center justify-center rounded-full border-[1.5px] border-edge bg-card font-display text-fine font-bold">
                        {i + 1}
                      </span>
                      <div className="flex flex-col gap-1.5 text-small">
                        {chips[i].length > 0 && (
                          <div className="flex flex-wrap gap-1.5 text-fine">
                            {chips[i].map((chip) => (
                              <span key={chip.name} className="rounded-full border border-tile-line bg-tile px-2.5 py-0.5">
                                <b>{chip.amount}</b> {chip.name}
                              </span>
                            ))}
                          </div>
                        )}
                        <p className="m-0 leading-snug">{step.text}</p>
                        {step.tip && <p className="m-0 rounded-field bg-tip px-2.5 py-1.5 text-fine text-tip-ink">{step.tip}</p>}
                        {i === l.steps.length - 1 && (
                          <p className="m-0 rounded-field bg-warn-soft px-2.5 py-1.5 text-fine text-warn">
                            Check: “175C” has no pan size. Add one so the bake time holds.
                          </p>
                        )}
                      </div>
                    </li>
                  ))}
                </ol>
              ))}
            </div>
          </div>
        </div>
      </div>
      <figcaption className="max-w-2xl text-body text-muted">
        Before and after: a pasted recipe becomes steps that list the ingredients they use, with
        amounts, right above each step. It fades through the three Levels; pick one to stay on it.
        The editor also flags anything missing, like a pan size.
      </figcaption>
    </figure>
  )
}
