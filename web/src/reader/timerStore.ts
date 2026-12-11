// Step timers (spec §8): a wait in a Step's text starts a timer when tapped. Timers count to an
// end time, so a phone that sleeps or a hidden tab catches up when it comes back; they're kept
// in this browser (localStorage) and survive a reload. A range counts to its low end, then rings
// "Check now" with the rest of the range to add. The sound is a chime made with Web Audio, and
// starting a timer turns on Keep screen on, as a timer only rings while the page is open.

export type Timer = {
  // `${slug}#${step}.${part}`: one timer per time in a Step's text.
  id: string
  slug: string
  // The Recipe's title, for the bar on another page.
  title: string
  // The Level whose Method it came from ("hobbyist").
  level: string
  // "4", or "4.2" for a substep.
  step: string
  // The time as the Step writes it: "27–30 minutes".
  label: string
  // Minutes: it rings at `low`; a range then offers the rest, up to `high`.
  low: number
  high: number
  // When it rings (ms since 1970), while it counts.
  endsAt: number
  // Paused: what was left (ms). null while it counts or rings.
  pausedLeft: number | null
  // The rest of the range was added: no more "+N min" offer.
  extended: boolean
}

const KEY = 'recipes-timers'
const MINUTE = 60_000
// A timer that rang this long ago is dropped when the page loads.
const FORGET_AFTER = 6 * 60 * MINUTE
// The chime repeats for a minute after a timer ends, then the bar shows it quietly.
export const RING_FOR = MINUTE

const EMPTY: Timer[] = []
let timers: Timer[] = EMPTY
let loaded = false
const listeners = new Set<() => void>()

function load() {
  if (loaded || typeof localStorage === 'undefined') return
  loaded = true
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    const now = Date.now()
    timers = Array.isArray(saved)
      ? (saved as Timer[]).filter(
          (t) => typeof t?.id === 'string' && (t.pausedLeft !== null || now - t.endsAt < FORGET_AFTER),
        )
      : EMPTY
  } catch {
    timers = EMPTY
  }
}

function save(next: Timer[]) {
  timers = next
  try {
    if (next.length) localStorage.setItem(KEY, JSON.stringify(next))
    else localStorage.removeItem(KEY)
  } catch {
    // Private browsing or a full store: the timers still run on this page.
  }
  for (const listener of listeners) listener()
}

function update(id: string, change: (t: Timer, now: number) => Timer) {
  const now = Date.now()
  save(timers.map((t) => (t.id === id ? change(t, now) : t)))
}

export function subscribeTimers(listener: () => void) {
  listeners.add(listener)
  // Another tab of this site changed them.
  const onStorage = (event: StorageEvent) => {
    if (event.key === KEY) {
      loaded = false
      load()
      listener()
    }
  }
  window.addEventListener('storage', onStorage)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', onStorage)
  }
}

export function getTimers(): Timer[] {
  load()
  return timers
}

export function getServerTimers(): Timer[] {
  return EMPTY
}

export function startTimer(timer: Pick<Timer, 'id' | 'slug' | 'title' | 'level' | 'step' | 'label' | 'low' | 'high'>) {
  load()
  if (timers.some((t) => t.id === timer.id)) return
  save([...timers, { ...timer, endsAt: Date.now() + timer.low * MINUTE, pausedLeft: null, extended: false }])
}

export function stopTimer(id: string) {
  save(timers.filter((t) => t.id !== id))
}

// +1 min while it counts; after it rang, a minute from now.
export function addMinute(id: string) {
  update(id, (t, now) =>
    t.pausedLeft !== null
      ? { ...t, pausedLeft: t.pausedLeft + MINUTE }
      : { ...t, endsAt: Math.max(t.endsAt, now) + MINUTE },
  )
}

// After a range's low end rang: count on to its high end.
export function extendTimer(id: string) {
  update(id, (t, now) => ({ ...t, endsAt: now + (t.high - t.low) * MINUTE, extended: true }))
}

export function pauseTimer(id: string) {
  update(id, (t, now) => (t.pausedLeft === null ? { ...t, pausedLeft: Math.max(0, t.endsAt - now) } : t))
}

export function resumeTimer(id: string) {
  update(id, (t, now) => (t.pausedLeft === null ? t : { ...t, endsAt: now + t.pausedLeft, pausedLeft: null }))
}

export function timeLeft(t: Timer, now: number): number {
  return t.pausedLeft ?? Math.max(0, t.endsAt - now)
}

export function isRinging(t: Timer, now: number): boolean {
  return t.pausedLeft === null && now >= t.endsAt
}

// A range that rang at its low end offers the rest of it: "+5 min".
export function extraMinutes(t: Timer): number {
  return t.extended ? 0 : t.high - t.low
}

// "18:42", "1:05:00"; seconds round up, so it reads 0:00 only when it rings.
export function clock(ms: number): string {
  const total = Math.ceil(ms / 1000)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = String(total % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`
}

// ---------- The clock ----------
// One clock for the step pills and the bar, so they show the same second. It ticks once a second
// while anything watches it, and reads the time afresh when a hidden page comes back.

let now = Date.now()
const clockListeners = new Set<() => void>()
let ticking: ReturnType<typeof setInterval> | undefined

function tick() {
  now = Date.now()
  for (const listener of clockListeners) listener()
}

export function subscribeClock(listener: () => void) {
  clockListeners.add(listener)
  if (clockListeners.size === 1) {
    now = Date.now()
    ticking = setInterval(tick, 1000)
    document.addEventListener('visibilitychange', tick)
  }
  return () => {
    clockListeners.delete(listener)
    if (clockListeners.size === 0) {
      clearInterval(ticking)
      document.removeEventListener('visibilitychange', tick)
    }
  }
}

export function getNow() {
  return now
}

// ---------- Keep screen on ----------
// The header's Keep screen on button and the timers share this: starting a timer turns it on.

let awake = false
const awakeListeners = new Set<() => void>()

export function subscribeAwake(listener: () => void) {
  awakeListeners.add(listener)
  return () => {
    awakeListeners.delete(listener)
  }
}

export function getAwake() {
  return awake
}

export function setAwake(on: boolean) {
  if (awake === on) return
  awake = on
  for (const listener of awakeListeners) listener()
}

export function canKeepAwake() {
  return typeof navigator !== 'undefined' && 'wakeLock' in navigator
}

// ---------- The chime ----------
// Browsers only play sound after a tap, so the tap that starts a timer readies it, and so does
// any later tap on a page with timers (after a reload, or once iOS suspended it in the
// background). On iOS 17+ a "transient" session lowers the Reader's music for the chime rather
// than stopping it.

type WithAudioSession = Navigator & { audioSession?: { type: string } }
let audio: AudioContext | undefined

export function readySound() {
  if (typeof AudioContext === 'undefined') return
  const session = (navigator as WithAudioSession).audioSession
  if (session) session.type = 'transient'
  audio ??= new AudioContext()
  void audio.resume()
}

// Two soft bell notes; `long` adds a third, for a timer that ends.
export function chime(long = false) {
  if (!audio) return
  if (audio.state !== 'running') {
    // A context made on this tap may still be starting: the start chime waits for it. A ring
    // doesn't (it repeats, and waiting ones would all sound at the next tap).
    if (!long) void audio.resume().then(() => play(false), () => {})
    return
  }
  play(long)
}

function play(long: boolean) {
  if (!audio || audio.state !== 'running') return
  const notes = long ? [880, 1175, 1568] : [880, 1320]
  const start = audio.currentTime + 0.02
  notes.forEach((frequency, i) => {
    const at = start + i * 0.18
    const tone = audio!.createOscillator()
    const gain = audio!.createGain()
    tone.type = 'sine'
    tone.frequency.value = frequency
    gain.gain.setValueAtTime(0.0001, at)
    gain.gain.exponentialRampToValueAtTime(0.35, at + 0.02)
    gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.9)
    tone.connect(gain).connect(audio!.destination)
    tone.start(at)
    tone.stop(at + 0.95)
  })
}

// For tests: forget every timer.
export function resetTimers() {
  timers = EMPTY
  loaded = false
  awake = false
}
