import { useEffect, useState } from 'react'
import { EquipmentIcon } from '../reader/equipmentIcons'
import { LEVELS as LEVEL_NAMES } from '../reader/recipe'

// What a demo run turns a pasted recipe into, drawn in the site's own styles: the pasted text on
// the left, the recipe it becomes on the right. The right side fades from Level to Level until the
// Reader picks one; it plays even when the system asks for less motion (a slow fade only). Above
// it, each Level's line from the recipe page's Level picker, the one on screen picked out.

// A shorter version of the site's own Brownies, and what a demo run made of it: each Level's steps
// are the run's own words, for the middle of the recipe (the cocoa, then the eggs and chocolate),
// numbered as in the run, below the Special Equipment it found. Expert drops the Author's reasons
// and what-goes-wrong notes; Beginner explains the terms and warns of the mistakes.
const pasted = `Brownies

134g dark chocolate
100g coconut oil
35g Dutch-process cocoa
150g sugar
3 eggs
130g date syrup
60g flour
3/4 tsp salt

Melt the chocolate and coconut oil in a heat-proof bowl over a saucepan of simmering water, stirring. Take it off the heat as soon as it's smooth, at 35-46C on a food thermometer. If oil pools on top, it has overheated.

While it's still warm, sift in the cocoa and stir. This blooms it and deepens the flavour.

Mix the sugar and eggs, then the date syrup. Once the chocolate is lukewarm, mix them in. If it's hot, the eggs curdle and the batter turns grainy.

Fold in the flour and salt, stopping as soon as the last streaks of flour disappear. Bake in an 8x8 pan lined with parchment paper at 190C for 27-30 min, until a toothpick comes out with moist crumbs.`

type Chip = { amount: string; name: string }
type Step = { number: number; chips: Chip[]; text: string; substeps?: string[] }
type Level = { name: string; steps: Step[] }

const cocoa: Chip[] = [{ amount: '35 g', name: 'dutch-process cocoa' }]
const wet: Chip[] = [
  { amount: '150 g', name: 'sugar' },
  { amount: '3', name: 'eggs' },
  { amount: '130 g', name: 'date syrup' },
]

/** The run's Special Equipment, as the recipe page lists it, with its icons. */
const equipment = ['8×8 square pan', 'parchment paper', 'food thermometer']

export const LEVELS: Level[] = [
  {
    name: 'Beginner',
    steps: [
      {
        number: 2,
        chips: cocoa,
        text: 'While it’s still warm, sift in the dutch-process cocoa and stir. This blooms it and deepens the flavour.',
        substeps: [
          'Sifting means shaking the cocoa through a sieve so it has no lumps. No sieve? Break up lumps with a fork first.',
          'Blooming means stirring cocoa into something warm so its flavour comes out stronger.',
          'Stir until smooth, with no dry cocoa or lumps left.',
        ],
      },
      {
        number: 3,
        chips: wet,
        text: 'In a separate bowl, mix the sugar and eggs, then the date syrup.',
        substeps: ['Mix by hand with a spoon or whisk, only until combined. Beating in lots of air makes brownies cakey.'],
      },
      {
        number: 4,
        chips: [],
        text: 'Once the dark chocolate is lukewarm, mix it into the egg mixture. If it’s hot, the eggs curdle and the batter turns grainy.',
        substeps: [
          'No thermometer? Lukewarm chocolate no longer steams, and the bowl’s outside is no longer hot when you lift it with a towel.',
          'Stir only until evenly combined.',
        ],
      },
    ],
  },
  {
    name: 'Hobbyist',
    steps: [
      {
        number: 2,
        chips: cocoa,
        text: 'While it’s still warm, sift in the dutch-process cocoa and stir. This blooms it and deepens the flavour.',
      },
      {
        number: 3,
        chips: wet,
        text: 'Mix the sugar and eggs, then the date syrup. Once the dark chocolate is lukewarm, mix them in. If it’s hot, the eggs curdle and the batter turns grainy.',
      },
    ],
  },
  {
    name: 'Expert',
    steps: [
      { number: 2, chips: cocoa, text: 'While still warm, sift in the dutch-process cocoa and stir.' },
      {
        number: 3,
        chips: wet,
        text: 'Mix the sugar and eggs, then the date syrup.',
        substeps: ['Once the dark chocolate mixture is lukewarm, mix it in.'],
      },
    ],
  },
]

/** How long each Level stays on screen, and how long it takes to fade out (and the next in). */
export const LEVEL_MS = 2000
export const FADE_MS = 1200

export function BeforeAfter() {
  const [level, setLevel] = useState(0)
  const [playing, setPlaying] = useState(true)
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
            <div className="flex flex-col gap-1.5">
              <span className="text-fine font-semibold">Special Equipment</span>
              <ul aria-label="Special Equipment" className="m-0 flex list-none flex-wrap gap-3 p-0">
                {equipment.map((name) => (
                  <li key={name} className="flex w-16 flex-col items-center gap-1 text-center text-fine leading-tight">
                    <span className="flex size-11 items-center justify-center rounded-field border border-tile-line bg-tile [&>svg]:size-7">
                      <EquipmentIcon name={name} />
                    </span>
                    {name}
                  </li>
                ))}
              </ul>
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
                  {l.steps.map((step) => (
                    <li key={step.number} className="flex gap-3">
                      <span aria-hidden="true" className="flex size-8 shrink-0 items-center justify-center rounded-full border-[1.5px] border-edge bg-card font-display text-fine font-bold">
                        {step.number}
                      </span>
                      <div className="flex flex-col gap-1.5 text-small">
                        {step.chips.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 text-fine">
                            {step.chips.map((chip) => (
                              <span key={chip.name} className="rounded-full border border-tile-line bg-tile px-2.5 py-0.5">
                                <b>{chip.amount}</b> {chip.name}
                              </span>
                            ))}
                          </div>
                        )}
                        <p className="m-0 leading-snug">{step.text}</p>
                        {step.substeps && (
                          <ol className="m-0 flex list-none flex-col gap-1 p-0 text-fine leading-snug text-muted">
                            {step.substeps.map((sub, si) => (
                              <li key={si} className="flex gap-1.5">
                                <span aria-hidden="true" className="shrink-0 font-semibold">
                                  {step.number}.{si + 1}
                                </span>
                                <span>{sub}</span>
                              </li>
                            ))}
                          </ol>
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
        amounts, right above each step, and the Special Equipment it needs is listed. Shown is the
        middle of the recipe, from blooming the cocoa to mixing in the eggs, as a real demo run wrote
        it at each Level: Expert drops the reasons, Beginner explains the terms and the mistakes to
        avoid. It fades through the three Levels; pick one to stay on it.
      </figcaption>
    </figure>
  )
}
