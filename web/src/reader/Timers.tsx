import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { Link } from 'react-router'
import { buttonClass, secondaryButtonClass } from '../buttons'
import type { Part } from './recipe'
import {
  RING_FOR,
  addMinute,
  canKeepAwake,
  chime,
  clock,
  extendTimer,
  extraMinutes,
  getAwake,
  getNow,
  getServerTimers,
  getTimers,
  isRinging,
  pauseTimer,
  readySound,
  resumeTimer,
  setAwake,
  startTimer,
  stopTimer,
  subscribeAwake,
  subscribeClock,
  subscribeTimers,
  timeLeft,
  type Timer,
} from './timerStore'

// Step timers on the recipe page (spec §8; Claude Design, "Step timer display options", A): the
// time in a Step is a pill that starts a timer, and a bar pinned to the bottom of the window
// lists every running timer with its controls (this Recipe's first), on the recipe page and Home.

const unchanging = () => () => {}

export function useTimers(): Timer[] {
  return useSyncExternalStore(subscribeTimers, getTimers, getServerTimers)
}

// The same wait at another Level: same Recipe, step and length. Its pill shows that timer, so a
// Level switch doesn't start a second one.
function sameWait(t: Timer, id: string, slug: string, step: string, low: number, high: number) {
  return t.id === id || (t.slug === slug && t.step === step && t.low === low && t.high === high)
}

// A changed wait's own timer: its id, or the same wait in the same chat Step after an edit moved
// it to another Part (the index at the end of the id). Never an Original timer, whose key has no
// chat mark.
function sameChangedWait(t: Timer, id: string, low: number, high: number) {
  const stepPrefix = id.slice(0, id.lastIndexOf('/') + 1)
  return t.id === id || (t.id.startsWith(stepPrefix) && t.low === low && t.high === high)
}

// The shared clock while anything counts; otherwise it stands still.
const still = () => () => {}
function useNow(ticking: boolean): number {
  return useSyncExternalStore(ticking ? subscribeClock : still, getNow, getNow)
}

const ClockGlyph = () => (
  <svg
    aria-hidden="true"
    width="14"
    height="14"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2.4"
    strokeLinecap="round"
    className="shrink-0"
  >
    <circle cx="12" cy="13" r="8" />
    <path d="M12 9v4l2 2M10 2h4" />
  </svg>
)

/** A wait in a Step's text: tapped, it starts this Step's timer; while it runs, it counts down.
 * A wait Recipe chat changed (`changed`) keeps the pill's look with its time in sage, and shows
 * only its own timer: a running Original timer never shows on it (spec-reader-chat §3.6). */
export function TimerPill({
  part,
  id,
  slug,
  title,
  step,
  changed = false,
}: {
  part: Part & { timer: NonNullable<Part['timer']> }
  id: string
  slug: string
  title: string
  step: string
  changed?: boolean
}) {
  const { min, max } = part.timer
  const timer = useTimers().find((t) => (changed ? sameChangedWait(t, id, min, max) : sameWait(t, id, slug, step, min, max)))
  const now = useNow(timer !== undefined && timer.pausedLeft === null)
  const running = timer !== undefined
  const left = timer && (isRinging(timer, now) ? 'now' : clock(timeLeft(timer, now)))
  return (
    <button
      type="button"
      // A tap on the time starts its timer; it doesn't cross the Step off.
      onClick={(event) => {
        event.stopPropagation()
        if (running) return
        readySound()
        chime()
        if (canKeepAwake()) setAwake(true)
        const level = id.slice(id.indexOf('#') + 1, id.indexOf('/'))
        startTimer({ id, slug, title, level, step, label: part.text, low: min, high: max })
      }}
      // The label replaces the button's text, so a changed wait says so in it.
      aria-label={`${changed ? 'changed: ' : ''}${running ? `${part.text}, timer running, ${left} left` : `Start a ${part.text} timer`}`}
      className={`relative inline-flex cursor-pointer items-center gap-1 rounded-full border px-2 align-baseline font-semibold after:absolute after:-inset-x-1 after:-inset-y-1 after:content-[''] ${
        running ? 'border-accent bg-accent-soft text-accent' : 'border-tile-line bg-tile text-ink hover:border-edge'
      }`}
    >
      <ClockGlyph />
      {changed ? (
        <ins data-chat-mark="" className="font-semibold text-sage no-underline">
          {part.text}
        </ins>
      ) : (
        part.text
      )}
      {running && <span className="tabular-nums">· {left}</span>}
    </button>
  )
}

const PauseGlyph = () => (
  <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
    <path d="M9 6v12M15 6v12" />
  </svg>
)
const PlayGlyph = () => (
  <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <path d="M8 5.5v13l10.5-6.5z" />
  </svg>
)
const StopGlyph = () => (
  <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
    <path d="M6 6l12 12M18 6 6 18" />
  </svg>
)

const roundButton =
  'inline-flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full border border-line-strong bg-card text-ink hover:border-edge'
const smallButton = 'min-h-11 shrink-0 whitespace-nowrap px-4'

function TimerRow({ timer, now, here }: { timer: Timer; now: number; here: boolean }) {
  const name = here ? (
    `Step ${timer.step} · ${timer.label}`
  ) : (
    <>
      <Link to={`/${encodeURIComponent(timer.slug)}`} className="text-accent underline underline-offset-2">
        {timer.title}
      </Link>{' '}
      · Step {timer.step} · {timer.label}
    </>
  )
  if (isRinging(timer, now)) {
    const extra = extraMinutes(timer)
    return (
      <li className="flex items-center gap-2 rounded-2xl border border-tile-line bg-hl px-3 py-2.5 sm:w-auto sm:min-w-[340px]">
        <div className="min-w-0 flex-1">
          <p className="truncate text-small text-ink">{name}</p>
          <p className="font-display text-heading font-bold text-ink">{extra ? 'Check now' : 'Time’s up'}</p>
          {extra > 0 && <p className="text-small text-ink">Up to {extra} more min</p>}
        </div>
        <button
          type="button"
          onClick={() => (extra ? extendTimer(timer.id) : addMinute(timer.id))}
          aria-label={extra ? `${extra} more minutes for step ${timer.step}` : `1 more minute for step ${timer.step}`}
          className={`${buttonClass} ${smallButton}`}
        >
          +{extra || 1} min
        </button>
        <button
          type="button"
          onClick={() => stopTimer(timer.id)}
          aria-label={`Stop the step ${timer.step} timer`}
          className={`${secondaryButtonClass} ${smallButton}`}
        >
          Stop
        </button>
      </li>
    )
  }
  const paused = timer.pausedLeft !== null
  return (
    <li className="flex items-center gap-2 px-1 py-1 sm:w-auto sm:min-w-[300px] sm:rounded-2xl sm:border sm:border-line sm:px-2">
      <div className="min-w-0 flex-1">
        <p className="truncate text-small text-muted">{name}</p>
        <p className="font-display text-section font-bold tabular-nums text-ink">
          {clock(timeLeft(timer, now))}
          {paused && <span className="ml-2 font-sans text-small font-medium text-muted">Paused</span>}
        </p>
      </div>
      <button
        type="button"
        onClick={() => addMinute(timer.id)}
        aria-label={`1 more minute for step ${timer.step}`}
        className={`${secondaryButtonClass} ${smallButton}`}
      >
        +1 min
      </button>
      <button
        type="button"
        onClick={() => (paused ? resumeTimer(timer.id) : pauseTimer(timer.id))}
        aria-label={`${paused ? 'Resume' : 'Pause'} the step ${timer.step} timer`}
        className={roundButton}
      >
        {paused ? <PlayGlyph /> : <PauseGlyph />}
      </button>
      <button type="button" onClick={() => stopTimer(timer.id)} aria-label={`Stop the step ${timer.step} timer`} className={roundButton}>
        <StopGlyph />
      </button>
    </li>
  )
}

// Holds the screen awake while Keep screen on is on (Screen Wake Lock API). A lock lapses when
// the page is hidden, so it's taken again when the page comes back; a refusal turns it off.
function useWakeLock(on: boolean) {
  useEffect(() => {
    if (!on || !canKeepAwake()) return
    let lock: WakeLockSentinel | undefined
    let asking = false
    let done = false
    const acquire = () => {
      // One lock at a time: none while one is held or on its way.
      if (asking || (lock && !lock.released)) return
      asking = true
      navigator.wakeLock
        .request('screen')
        .then((sentinel) => {
          if (done) void sentinel.release()
          else lock = sentinel
        })
        .catch(() => {
          if (!done) setAwake(false)
        })
        .finally(() => {
          asking = false
        })
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') acquire()
    }
    acquire()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      done = true
      document.removeEventListener('visibilitychange', onVisible)
      void lock?.release()
    }
  }, [on])
}

function ringText(t: Timer) {
  const extra = extraMinutes(t)
  return `Step ${t.step} timer: ${extra ? `check now, up to ${extra} more minutes` : 'time’s up'}.`
}

/** Every running timer in a bar pinned to the bottom of the window (`slug`'s first), with a
 * spacer as tall as it so the page's end can scroll clear of it. Rings with a chime for a minute
 * after one ends, and holds the screen awake while Keep screen on is on. */
export function TimerBar({ slug }: { slug?: string }) {
  const all = useTimers()
  const timers = [...all.filter((t) => t.slug === slug), ...all.filter((t) => t.slug !== slug)]
  const now = useNow(timers.length > 0)
  const awake = useSyncExternalStore(subscribeAwake, getAwake, () => false)
  const supported = useSyncExternalStore(unchanging, canKeepAwake, () => false)
  const bar = useRef<HTMLDivElement>(null)
  const [height, setHeight] = useState(0)
  useWakeLock(awake)

  // A chime every other second for a timer that ended under a minute ago.
  const ringing = timers.some((t) => isRinging(t, now) && now - t.endsAt < RING_FOR)
  const second = Math.floor(now / 1000)
  useEffect(() => {
    if (ringing && second % 2 === 0) chime(true)
  }, [ringing, second])

  // Sound needs a tap: after a reload, or once iOS suspended it, the next tap anywhere readies it.
  const any = timers.length > 0
  useEffect(() => {
    if (!any) return
    document.addEventListener('pointerdown', readySound)
    return () => document.removeEventListener('pointerdown', readySound)
  }, [any])

  useLayoutEffect(() => {
    const element = bar.current
    if (!element) {
      setHeight(0)
      return
    }
    const measure = () => setHeight(element.offsetHeight)
    measure()
    const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(measure)
    observer?.observe(element)
    return () => observer?.disconnect()
  }, [timers.length])

  // Always in the page, so screen readers announce what it says when a timer ends.
  const announcement = timers
    .filter((t) => isRinging(t, now))
    .map(ringText)
    .join(' ')
  const live = (
    <p aria-live="assertive" className="sr-only">
      {announcement}
    </p>
  )
  if (!timers.length) return live
  const note = !supported
    ? 'Keep this page open with the screen on so timers can ring.'
    : awake
      ? 'Screen stays on while timers run.'
      : 'Turn on Keep screen on so timers can ring.'
  return (
    <>
      {live}
      <div aria-hidden="true" style={{ height }} />
      <div
        ref={bar}
        role="region"
        aria-label="Timers"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-line-strong bg-card shadow-[0_-6px_18px_rgba(29,36,64,0.08)]"
      >
        <div className="mx-auto flex max-w-[1120px] flex-col gap-1.5 px-3 pt-2 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:flex-row sm:items-center sm:gap-4 sm:px-6 sm:py-3">
          <p className="text-fine text-muted sm:min-w-48 sm:flex-1 sm:text-small">
            {supported && !awake ? (
              // Home has no Keep screen on button: the bar offers it.
              <button
                type="button"
                onClick={() => setAwake(true)}
                className="cursor-pointer text-accent underline underline-offset-2"
              >
                {note}
              </button>
            ) : (
              note
            )}
          </p>
          <ul className="flex flex-col gap-1.5 sm:flex-row sm:flex-wrap sm:justify-end sm:gap-3">
            {timers.map((t) => (
              <TimerRow key={t.id} timer={t} now={now} here={t.slug === slug} />
            ))}
          </ul>
        </div>
      </div>
    </>
  )
}
