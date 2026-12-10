import { useEffect, useState, useSyncExternalStore } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { buttonClass, secondaryButtonClass } from '../buttons'
import { fetchShowcase } from '../reader/home'
import { markOffered, setTourPlace, stepPath, stepsFor, useTourPlace, wasOffered, type TourPlace } from './tourState'

// On the Reader's pages (it sits under SiteHeader): the one-time offer of a tour, and the tour's
// card while it runs. The card stays at the foot of the screen and rings what it's about.

export function Tour() {
  const place = useTourPlace()
  // Never in the server's HTML: storage is the browser's.
  const inBrowser = useSyncExternalStore(unchanging, () => true, () => false)
  if (!inBrowser) return null
  return place ? <TourCard place={place} /> : <TourOffer />
}

const unchanging = () => () => {}

// Offered where Readers browse (home and the Demo), never on a recipe page, where they may be
// mid-bake; a first visit that lands on a recipe doesn't use up the offer.
const OFFERED_ON = new Set(['', '/demo'])

function TourOffer() {
  const { pathname } = useLocation()
  const page = pathname.replace(/^\/recipes(?=\/|$)/, '').replace(/\/$/, '')
  return OFFERED_ON.has(page) ? <TourOfferCard /> : null
}

function TourOfferCard() {
  const navigate = useNavigate()
  // Offered once ever: marked as soon as it shows, whatever the Reader does with it.
  const [show] = useState(() => !wasOffered())
  const [open, setOpen] = useState(show)
  useEffect(() => {
    if (show) markOffered()
  }, [show])
  if (!open) return null

  const start = () => {
    setOpen(false)
    setTourPlace({ step: 0 })
    navigate('/demo')
    // The finished Recipe the tour shows: the Showcase Recipe. Without one it ends after the Demo.
    fetchShowcase()
      .then((card) => {
        const slug = card?.slug
        if (slug) setTourPlace({ step: 0, slug })
      })
      .catch(() => {})
  }

  return (
    <aside
      aria-label="Tour"
      className="fixed right-4 bottom-4 left-4 z-50 flex flex-col gap-3 rounded-card border border-line bg-card p-4 text-small shadow-lg sm:left-auto sm:w-80"
    >
      <p className="m-0">
        <span className="font-semibold">New here?</span> Take a short tour: see a pasted recipe
        turned into a finished one, then try it at each level.
      </p>
      <div className="flex gap-2">
        <button type="button" className={buttonClass} onClick={start}>
          Take the tour
        </button>
        <button type="button" className={secondaryButtonClass} onClick={() => setOpen(false)}>
          No thanks
        </button>
      </div>
    </aside>
  )
}

function TourCard({ place }: { place: TourPlace }) {
  const navigate = useNavigate()
  const location = useLocation()
  const steps = stepsFor(place)
  const index = Math.min(place.step, steps.length - 1)
  const step = steps[index]
  const at = stepPath(step, place.slug)
  const here = location.pathname === at.pathname && (at.search === '' || location.search === at.search)

  // Ring what the step is about once it's on the page (a recipe loads after the page does).
  useEffect(() => {
    if (!here) return
    let ringed: Element | null = null
    const find = () => {
      ringed = document.querySelector(step.target)
      if (!ringed) return false
      ringed.classList.add('tour-target')
      ringed.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
      return true
    }
    let timer: ReturnType<typeof setInterval> | undefined
    if (!find()) {
      let tries = 0
      timer = setInterval(() => {
        if (find() || ++tries > 50) clearInterval(timer)
      }, 100)
    }
    return () => {
      clearInterval(timer)
      ringed?.classList.remove('tour-target')
    }
  }, [here, step.target])

  const go = (next: number) => {
    setTourPlace({ ...place, step: next })
    const to = stepPath(steps[next], place.slug)
    navigate(to, { replace: to.pathname === location.pathname })
  }
  const end = () => setTourPlace(null)
  const last = index === steps.length - 1

  return (
    <aside
      aria-label="Tour"
      className="fixed right-4 bottom-4 left-4 z-50 flex flex-col gap-2 rounded-card border border-accent bg-card p-4 text-small shadow-lg sm:left-auto sm:w-96"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="m-0 font-display text-base font-bold">{step.title}</h2>
        <span className="shrink-0 text-fine text-faint">
          {index + 1} of {steps.length}
        </span>
      </div>
      <p className="m-0 text-muted">{step.text}</p>
      <div className="mt-1 flex items-center gap-2">
        {here ? (
          last ? (
            <button type="button" className={buttonClass} onClick={end}>
              Done
            </button>
          ) : (
            <button type="button" className={buttonClass} onClick={() => go(index + 1)}>
              Next
            </button>
          )
        ) : (
          <button type="button" className={buttonClass} onClick={() => go(index)}>
            Continue the tour
          </button>
        )}
        {index > 0 && here && (
          <button type="button" className={secondaryButtonClass} onClick={() => go(index - 1)}>
            Back
          </button>
        )}
        <button type="button" className="ml-auto cursor-pointer border-0 bg-transparent text-fine text-muted underline" onClick={end}>
          End tour
        </button>
      </div>
    </aside>
  )
}
