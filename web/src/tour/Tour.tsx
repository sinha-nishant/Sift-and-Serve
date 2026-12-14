import { useClientOrOwn } from '../useAction'
import { useEffect, useState, useSyncExternalStore, type MouseEventHandler, type ReactNode } from 'react'
import { ACTIONS, EVENTS, Joyride, type EventHandler, type Options, type TooltipRenderProps } from 'react-joyride'
import { useLocation, useNavigate } from 'react-router'
import { buttonClass, secondaryButtonClass } from '../buttons'
import { recipeCardsQuery, showcaseCard } from '../reader/home'
import { markOffered, setTourPlace, stepPath, stepsFor, useTourPlace, wasOffered, type TourPlace } from './tourState'

// On the Reader's pages (it sits under SiteHeader): the one-time offer of a tour, and the tour
// while it runs. React Joyride points at and spotlights each step's target; we keep its place
// (tourState) so the tour carries across the pages it visits, and draw its card ourselves.

export function Tour() {
  const place = useTourPlace()
  // Never in the server's HTML: storage is the browser's.
  const inBrowser = useSyncExternalStore(unchanging, () => true, () => false)
  if (!inBrowser) return null
  return place ? <TourSteps place={place} /> : <TourOffer />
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
  // In the design system's views (no QueryClientProvider) the card has a client of its own.
  const queryClient = useClientOrOwn()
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
    // The cards the home page or the Demo already asked for are reused, not asked for again.
    queryClient
      .fetchQuery(recipeCardsQuery())
      .then((cards) => {
        const slug = showcaseCard(cards)?.slug
        if (slug) setTourPlace({ step: 0, slug })
      })
      .catch(() => {})
  }

  return <TourOfferCardView onStart={start} onDismiss={() => setOpen(false)} />
}

/** The tour's one-time offer, drawn only from its props: "Take the tour" or "No thanks". */
export function TourOfferCardView({ onStart, onDismiss }: { onStart: () => void; onDismiss: () => void }) {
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
        <button type="button" className={buttonClass} onClick={onStart}>
          Take the tour
        </button>
        <button type="button" className={secondaryButtonClass} onClick={onDismiss}>
          No thanks
        </button>
      </div>
    </aside>
  )
}

// Joyride runs only on the page the current step lives on. Our place drives it (controlled mode):
// its Next/Back come back as events, and we move the place, and the page, ourselves.
function TourSteps({ place }: { place: TourPlace }) {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const steps = stepsFor(place)
  const index = Math.min(place.step, steps.length - 1)
  const here = pathname === stepPath(steps[index], place.slug).pathname
  const joyrideSteps = steps.map((step) => ({ target: step.target, title: step.title, content: step.text }))

  const go = (next: number) => {
    if (next < 0 || next >= steps.length) return setTourPlace(null)
    setTourPlace({ ...place, step: next })
    const to = stepPath(steps[next], place.slug)
    navigate(to, { replace: to.pathname === pathname })
  }
  const end = () => setTourPlace(null)

  const onEvent: EventHandler = ({ type, action, index: at }) => {
    const back = action === ACTIONS.PREV
    if (type === EVENTS.TOUR_END || action === ACTIONS.CLOSE || action === ACTIONS.SKIP) end()
    else if (type === EVENTS.STEP_AFTER || type === EVENTS.TARGET_NOT_FOUND) go(at + (back ? -1 : 1))
  }

  if (!here) {
    return (
      <TourCard className="fixed right-4 bottom-4 left-4 z-50 sm:left-auto" title={steps[index].title} index={index} size={steps.length}>
        <button type="button" className={buttonClass} onClick={() => go(index)}>
          Continue the tour
        </button>
        <EndButton onClick={end} />
      </TourCard>
    )
  }
  return (
    <Joyride
      run
      continuous
      stepIndex={index}
      steps={joyrideSteps}
      tooltipComponent={TourTooltip}
      onEvent={onEvent}
      options={JOYRIDE_OPTIONS}
    />
  )
}

const JOYRIDE_OPTIONS: Partial<Options> = {
  skipBeacon: true,
  overlayClickAction: false,
  // A finished Recipe's page loads its Recipe after the page itself.
  targetWaitTimeout: 5000,
  arrowColor: 'var(--card)',
  spotlightRadius: 12,
  zIndex: 50,
}

function TourTooltip({ step, index, size, isLastStep, primaryProps, backProps, skipProps, tooltipProps }: TooltipRenderProps) {
  return (
    <TourCard {...tooltipProps} title={step.title} index={index} size={size} text={step.content}>
      <button type="button" className={buttonClass} onClick={primaryProps.onClick}>
        {isLastStep ? 'Done' : 'Next'}
      </button>
      {index > 0 && (
        <button type="button" className={secondaryButtonClass} onClick={backProps.onClick}>
          Back
        </button>
      )}
      <EndButton onClick={skipProps.onClick} />
    </TourCard>
  )
}

export type TourCardProps = {
  title: ReactNode
  text?: ReactNode
  index: number
  size: number
  className?: string
  children: ReactNode
  role?: string
  'aria-modal'?: boolean
}

export function TourCard({ title, text, index, size, className = '', children, ...rest }: TourCardProps) {
  return (
    <aside
      aria-label="Tour"
      {...rest}
      className={`flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2 rounded-card border border-accent bg-card p-4 text-small shadow-lg ${className}`}
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="m-0 font-display text-base font-bold">{title}</h2>
        <span className="shrink-0 text-fine text-faint">
          {index + 1} of {size}
        </span>
      </div>
      {text && <p className="m-0 text-muted">{text}</p>}
      <div className="mt-1 flex items-center gap-2">{children}</div>
    </aside>
  )
}

export function EndButton({ onClick }: { onClick: MouseEventHandler<HTMLElement> }) {
  return (
    <button type="button" className="ml-auto cursor-pointer border-0 bg-transparent text-fine text-muted underline" onClick={onClick}>
      End tour
    </button>
  )
}
