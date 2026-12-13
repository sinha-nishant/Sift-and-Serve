import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Turnstile, type TurnstileHandle } from '../../admin/Turnstile'
import type { Factor, Level, ReaderRecipe, ScaleChoice } from '../recipe'
import type { ChatConfig } from './chatApi'
import { chipsFor } from './chips'
import * as copy from './copy'
import { CORNER_GAP, type ChatLayout } from './layout'
import { ChatGlyph } from './ChatGlyph'
import { dataOf, isTap, tappedOption, textOf, type ChatMessage } from './messages'
import { useRecipeChat, type ChatLimit, type ChatProblem, type ChatSummary, type OutsideTurn } from './useRecipeChat'

// The chat panel (spec-reader-chat §3.2, §3.3; the canvas's ChatPanel board): header with Start
// over and Close, the Start over confirmation, the log, and the composer with "AI suggestions" and
// the counter. Loaded lazily by `ChatLauncher` only when the Reader opens chat or a session
// exists, so `ai` and `@ai-sdk/react` stay out of every other page load. It stays mounted while
// closed, so a reply keeps streaming and the launcher keeps its dot and last reply.

export type ChatPanelProps = {
  recipe: ReaderRecipe
  /** What the Reader is looking at: sent with each call. */
  level: Level
  factor: Factor
  /** "Switch to 2×": moves the page's Scale control (no AI call). */
  switchScale: (factor: Factor) => void
  config: ChatConfig | undefined
  /** `chat/config` refused the session's token: its `detail`. */
  refused?: string
  signedIn: boolean
  open: boolean
  layout: ChatLayout
  /** The Step timer bar's height: the panel stops above it. */
  bottom: number
  onClose: () => void
  onSummary?: (summary: ChatSummary) => void
  onChatChanged?: () => void
  /** A call the page made outside the log (a Level rewrite). */
  outside?: OutsideTurn
}

// Text sizes (§3.1): title 17 px (16 on phone), what is read or tapped 15 (14), fine print 13
// (12), the message box 15 (16 on phone, so iOS doesn't zoom).
const SIZES = {
  wide: { title: 'text-[17px]', body: 'text-[15px]', fine: 'text-[13px]', input: 'text-[15px]' },
  phone: { title: 'text-[16px]', body: 'text-[14px]', fine: 'text-[12px]', input: 'text-[16px]' },
}
type Sizes = (typeof SIZES)['wide']

export function ChatPanel({
  recipe,
  level,
  factor,
  switchScale,
  config,
  refused,
  signedIn,
  open,
  layout,
  bottom,
  onClose,
  onSummary,
  onChatChanged,
  outside,
}: ChatPanelProps) {
  const [draft, setDraft] = useState('')
  const chat = useRecipeChat({
    slug: recipe.slug,
    signedIn,
    level,
    scale: factor,
    config,
    refused,
    onChatChanged,
    onSummary,
    onRestoreDraft: setDraft,
    outside,
  })
  const [confirming, setConfirming] = useState(false)
  const [startOverFailed, setStartOverFailed] = useState(false)
  const startOverButton = useRef<HTMLButtonElement>(null)
  const keepButton = useRef<HTMLButtonElement>(null)
  const turnstile = useRef<TurnstileHandle>(null)
  const log = useRef<HTMLDivElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const sizes = layout === 'sheet' ? SIZES.phone : SIZES.wide
  const sheet = layout === 'sheet'

  // Scrolled to the newest message.
  useEffect(() => {
    const element = log.current
    if (element && open) element.scrollTop = element.scrollHeight
  }, [chat.messages, chat.status, chat.problem, open])

  // Opening moves focus into the panel. Escape inside it closes it (or cancels Start over).
  useEffect(() => {
    if (open) (input.current ?? closeButton.current)?.focus()
  }, [open])

  // The Start over confirmation takes focus, so it is announced and answered from the keyboard.
  useEffect(() => {
    if (confirming) keepButton.current?.focus()
  }, [confirming])

  const cancelStartOver = () => {
    setConfirming(false)
    setStartOverFailed(false)
    startOverButton.current?.focus()
  }
  const confirmStartOver = () => {
    setStartOverFailed(false)
    chat.startOver().then(
      () => {
        setConfirming(false)
        setDraft('')
        ;(input.current ?? closeButton.current)?.focus()
      },
      () => setStartOverFailed(true),
    )
  }

  const stopped = Boolean(chat.refused) || chat.limit !== undefined || chat.expired || chat.loading
  const canTap = !chat.busy && !stopped
  const canSend = canTap && (!chat.needsTurnstile || Boolean(chat.turnstile))

  const send = (text: string) => {
    const words = text.trim().slice(0, copy.MAX_MESSAGE)
    if (!words || !canSend) return
    chat.send(words)
    if (chat.needsTurnstile) turnstile.current?.reset()
  }
  const tryAgain = () => {
    chat.tryAgain()
    if (chat.needsTurnstile) turnstile.current?.reset()
  }
  const showMe = () => {
    onClose()
    document.querySelector('[data-chat-mark]')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  const messages = chat.messages
  const lastIndex = messages.length - 1
  const last = messages[lastIndex]
  const lastText = last?.role === 'assistant' ? last.parts.find((p) => p.type === 'text') : undefined
  const thinking =
    chat.busy && (last?.role !== 'assistant' || (lastText === undefined && !hasOutcome(last)))

  // On a laptop a floating card in the corner (the ChatLaptopCorner board): 304 px wide, up to
  // 600 px tall and never taller than the window less 48 px and the Step timer bar. It rises out of
  // the corner button; with reduced motion it just appears.
  const frame = sheet
    ? 'inset-x-0 h-[85dvh] rounded-t-[20px] border border-b-0 border-line-strong shadow-[0_-6px_18px_rgba(29,36,64,0.14)]'
    : 'right-6 w-[304px] origin-bottom-right overflow-hidden rounded-[20px] border border-line-strong shadow-2xl motion-safe:animate-chat-rise'
  const place = sheet
    ? { bottom, maxHeight: `calc(100dvh - ${bottom}px - 24px)` }
    : { bottom: bottom + CORNER_GAP, height: `min(600px, calc(100dvh - ${bottom + 2 * CORNER_GAP}px))` }

  return (
    <aside
      aria-label={copy.PANEL_LABEL}
      hidden={!open}
      data-layout={layout}
      className={`fixed z-40 flex-col bg-card text-ink ${frame} ${open ? 'flex' : 'hidden'}`}
      style={place}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return
        if (confirming) cancelStartOver()
        else onClose()
      }}
    >
      {sheet && <span aria-hidden="true" className="mx-auto mt-2 h-1 w-10 shrink-0 rounded-full bg-line-strong" />}
      <div className="flex items-center gap-2 border-b border-line px-4 py-3">
        <ChatGlyph />
        <h2 className={`min-w-0 flex-1 font-display font-bold ${sizes.title}`}>{copy.TITLE}</h2>
        {messages.length > 0 && (
          <button
            ref={startOverButton}
            type="button"
            aria-label={copy.START_OVER}
            title={copy.START_OVER}
            disabled={chat.busy}
            onClick={() => setConfirming(true)}
            className="flex size-9 cursor-pointer items-center justify-center rounded-full text-muted hover:bg-seg hover:text-ink disabled:cursor-default disabled:opacity-40"
          >
            <StartOverIcon />
          </button>
        )}
        <button
          ref={closeButton}
          type="button"
          aria-label={copy.CLOSE}
          onClick={onClose}
          className="flex size-9 cursor-pointer items-center justify-center rounded-full text-muted hover:bg-seg hover:text-ink"
        >
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
            <path d="M6 6l12 12M18 6 6 18" />
          </svg>
        </button>
      </div>

      {confirming && (
        <div
          role="alertdialog"
          aria-label={copy.START_OVER}
          aria-describedby="chat-start-over"
          className={`flex flex-col gap-2 border-b border-line bg-seg px-4 py-3 ${sizes.body}`}
        >
          <p id="chat-start-over">{copy.CONFIRM_START_OVER}</p>
          {startOverFailed && <p role="alert">{copy.START_OVER_FAILED}</p>}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={confirmStartOver}
              className="min-h-10 cursor-pointer rounded-full bg-accent px-4 py-1.5 font-semibold text-on-accent hover:bg-accent-hover"
            >
              {copy.CLEAR_CHAT}
            </button>
            <button
              ref={keepButton}
              type="button"
              onClick={cancelStartOver}
              className="min-h-10 cursor-pointer rounded-full px-4 py-1.5 font-semibold text-accent hover:bg-card"
            >
              {copy.KEEP}
            </button>
          </div>
        </div>
      )}

      <div
        ref={log}
        role="log"
        aria-live="polite"
        aria-label={copy.LOG_LABEL}
        className={`flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4 ${sizes.body}`}
      >
        {!chat.signedIn && <Notice notice={copy.NOT_SAVED} />}
        {messages.length === 0 && !chat.loading && (
          <div className="flex flex-col gap-3">
            <p className="text-muted">{copy.INTRO}</p>
            <ul aria-label={copy.SUGGESTIONS_LABEL} className="flex flex-wrap gap-2">
              {chipsFor(recipe).map((chip) => (
                <li key={chip}>
                  <button
                    type="button"
                    disabled={!canSend}
                    onClick={() => send(chip)}
                    className="min-h-10 cursor-pointer rounded-full border border-line-strong bg-card px-3 py-1.5 text-left text-ink hover:border-accent disabled:cursor-default disabled:opacity-50"
                  >
                    {chip}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {messages.map((message, i) =>
          message.role === 'user' ? (
            <p
              key={message.id}
              className="max-w-[85%] self-end rounded-2xl rounded-br-md bg-accent-soft px-3.5 py-2 text-ink"
            >
              {isTap(messages, i) && <span className="sr-only">{copy.CHOSE}</span>}
              {textOf(message)}
            </p>
          ) : (
            <Reply
              key={message.id}
              message={message}
              tapped={tappedOption(messages, i)}
              latest={i === lastIndex}
              streaming={chat.busy && i === lastIndex}
              canTap={canTap && i === lastIndex}
              canRetry={canSend && i === lastIndex}
              scales={recipe.scales}
              factor={factor}
              sizes={sizes}
              onTap={chat.tap}
              onTryAgain={tryAgain}
              onSwitch={switchScale}
              onShowMe={sheet ? showMe : undefined}
            />
          ),
        )}

        {thinking && (
          <p role="status" className="flex items-center gap-1.5 text-muted">
            <span aria-hidden="true" className="flex items-center gap-1">
              <Dot delay="0ms" />
              <Dot delay="150ms" />
              <Dot delay="300ms" />
            </span>
            <span>{copy.THINKING}</span>
          </p>
        )}

        {chat.problem && <Problem problem={chat.problem} canRetry={canSend} sizes={sizes} onTryAgain={tryAgain} />}
      </div>

      <div className="border-t border-line px-4 pt-3 pb-3">
        {chat.refused ? (
          <p role="status" className="rounded-xl bg-seg px-3.5 py-2.5 text-ink">
            {chat.refused}
          </p>
        ) : chat.limit ? (
          <Notice notice={limitNotice(chat.limit)} status />
        ) : chat.expired ? (
          <Notice notice={copy.EXPIRED} status />
        ) : (
          <>
            {chat.needsTurnstile && config?.siteKey && (
              // The widget is 300 px wide when Cloudflare draws it; the card's content is 270 px, so
              // in the corner it takes the padding too (302 px inside the border), centred; a failed
              // check's message keeps the padding.
              <div className={sheet ? 'mb-2' : '-mx-4 mb-2 flex justify-center'} data-testid="turnstile-slot">
                <Turnstile
                  ref={turnstile}
                  siteKey={config.siteKey}
                  onToken={chat.setTurnstile}
                  problemClassName={sheet ? '' : 'px-4'}
                />
              </div>
            )}
            <form
              className={`flex items-end gap-2 ${chat.busy ? 'opacity-50' : ''}`}
              onSubmit={(event) => {
                event.preventDefault()
                send(draft)
                if (draft.trim() && canSend) setDraft('')
              }}
            >
              <label className="sr-only" htmlFor="chat-message">
                {copy.MESSAGE_LABEL}
              </label>
              <input
                ref={input}
                id="chat-message"
                value={draft}
                maxLength={copy.MAX_MESSAGE}
                disabled={chat.busy}
                onChange={(event) => setDraft(event.target.value.slice(0, copy.MAX_MESSAGE))}
                placeholder={copy.PLACEHOLDER}
                autoComplete="off"
                className={`min-h-11 min-w-0 flex-1 rounded-field border border-line-strong bg-card px-3 text-ink placeholder:text-faint focus:border-accent focus:outline-none ${sizes.input}`}
              />
              <button
                type="submit"
                aria-label={copy.SEND}
                disabled={!canSend || !draft.trim()}
                className="flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full bg-accent text-on-accent hover:bg-accent-hover disabled:cursor-default disabled:opacity-40"
              >
                <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 19V5M5 12l7-7 7 7" />
                </svg>
              </button>
            </form>
          </>
        )}
        <p className={`mt-2 text-faint ${sizes.fine}`}>{copy.AI_SUGGESTIONS}</p>
        {chat.counts && chat.counts.chat_limit !== null && chat.counts.day_limit !== null && (
          <p className={`text-faint ${sizes.fine}`}>
            {copy.counter(
              Math.min(chat.counts.chat_used ?? 0, chat.counts.chat_limit),
              chat.counts.chat_limit,
              Math.min(chat.counts.day_used ?? 0, chat.counts.day_limit),
              chat.counts.day_limit,
            )}
          </p>
        )}
      </div>
    </aside>
  )
}

// Whether a reply has its edits' outcome (the "Updating the recipe…" spinner then stops).
function hasOutcome(message: ChatMessage | undefined): boolean {
  return message !== undefined && (dataOf(message, 'chat-edits') !== undefined || dataOf(message, 'edits-failed') !== undefined)
}

function limitNotice(limit: ChatLimit): copy.Notice {
  return limit.kind === 'chat' ? copy.chatLimitReached() : copy.dayLimitReached(limit.hours)
}

function Reply({
  message,
  tapped,
  latest,
  streaming,
  canTap,
  canRetry,
  scales,
  factor,
  sizes,
  onTap,
  onTryAgain,
  onSwitch,
  onShowMe,
}: {
  message: ChatMessage
  tapped: string | undefined
  latest: boolean
  streaming: boolean
  canTap: boolean
  canRetry: boolean
  scales: ScaleChoice[]
  factor: Factor
  sizes: Sizes
  onTap: (option: string) => void
  onTryAgain: () => void
  onSwitch: (factor: Factor) => void
  onShowMe?: () => void
}) {
  const text = message.parts.find((part) => part.type === 'text')
  const options = dataOf(message, 'options')
  const edits = dataOf(message, 'chat-edits')
  const failed = dataOf(message, 'edits-failed')
  const switchTo = dataOf(message, 'switch-scale')
  const scale = switchTo ? scales.find((s) => s.factor === switchTo.scale && s.available) : undefined
  const updating = streaming && text?.state === 'done' && !edits && !failed
  return (
    <div className="flex max-w-[92%] flex-col gap-2.5">
      {text && (
        <p className="leading-relaxed whitespace-pre-wrap text-ink">
          {text.text}
          {streaming && text.state === 'streaming' && (
            <span aria-hidden="true" data-testid="caret" className="ml-0.5 inline-block h-4 w-1.5 translate-y-0.5 animate-pulse rounded-sm bg-accent" />
          )}
        </p>
      )}
      {options && options.options.length > 0 && (
        <div role="group" aria-label={copy.OPTIONS_LABEL} className="flex flex-wrap gap-2">
          {options.options.map((option) => {
            const chosen = tapped === option
            return (
              <button
                key={option}
                type="button"
                aria-pressed={chosen}
                disabled={tapped !== undefined || !canTap || !latest}
                onClick={() => onTap(option)}
                className={`min-h-10 cursor-pointer rounded-full px-4 py-2 font-semibold disabled:cursor-default ${
                  chosen
                    ? 'border-[1.5px] border-accent bg-accent text-on-accent'
                    : tapped !== undefined
                      ? 'border border-line text-faint opacity-60'
                      : 'border-[1.5px] border-accent bg-card text-accent hover:bg-accent-soft disabled:opacity-50'
                }`}
              >
                {option}
              </button>
            )
          })}
        </div>
      )}
      {scale && (
        factor === scale.factor ? (
          <p className="text-muted">{copy.switched(scale.label, scale.pan)}</p>
        ) : (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <button
              type="button"
              onClick={() => onSwitch(scale.factor)}
              className="min-h-10 cursor-pointer rounded-full bg-accent px-4 py-2 font-semibold text-on-accent hover:bg-accent-hover"
            >
              {copy.switchTo(scale.label)}
            </button>
            <span className={`text-faint ${sizes.fine}`}>{copy.SWITCH_IS_FREE}</span>
          </div>
        )
      )}
      {updating && (
        <p role="status" className="flex items-center gap-2 text-muted">
          <span aria-hidden="true" className="inline-block size-4 shrink-0 animate-spin rounded-full border-2 border-sage-soft border-t-sage" />
          {copy.UPDATING}
        </p>
      )}
      {edits && (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-sage-line bg-sage-soft px-3 py-2 text-ink">
          <span aria-hidden="true" className="size-2.5 shrink-0 rounded-full bg-sage" />
          <span className="flex-1">{copy.EDITS_LANDED}</span>
          {onShowMe && (
            <button type="button" onClick={onShowMe} className="cursor-pointer font-semibold text-sage underline underline-offset-2">
              {copy.SHOW_ME}
            </button>
          )}
        </p>
      )}
      {failed && (
        <div className="flex flex-col gap-2 rounded-xl bg-seg px-3.5 py-2.5">
          <NoticeText notice={copy.EDITS_FAILED} />
          {latest && (
            <TryAgain disabled={!canRetry} onClick={onTryAgain} fine={copy.TRY_AGAIN_IS_FREE} sizes={sizes} />
          )}
        </div>
      )}
    </div>
  )
}

// A reply that ended before its stream (JSON) or during it.
function Problem({
  problem,
  canRetry,
  sizes,
  onTryAgain,
}: {
  problem: ChatProblem
  canRetry: boolean
  sizes: Sizes
  onTryAgain: () => void
}) {
  if (problem.kind === 'interrupted') {
    const notice = knownNotice(problem.text)
    return (
      <div role="alert" className="flex flex-col gap-2 rounded-xl bg-seg px-3.5 py-2.5">
        {notice ? <NoticeText notice={notice} /> : <b className="font-semibold">{copy.INTERRUPTED}</b>}
        <TryAgain disabled={!canRetry} onClick={onTryAgain} sizes={sizes} />
      </div>
    )
  }
  const { detail } = problem.refusal
  const notice = knownNotice(detail)
  return (
    <div role="alert" className="rounded-xl bg-seg px-3.5 py-2.5">
      {notice ? (
        <NoticeText notice={notice} />
      ) : copy.sameText(detail, copy.CAPTCHA_FAILED) ? (
        <p>{copy.CAPTCHA_FAILED}</p>
      ) : (
        <p>{detail}</p>
      )}
    </div>
  )
}

// The server's resting and busy messages, in the panel's own words.
function knownNotice(text: string): copy.Notice | undefined {
  for (const notice of [copy.RESTING, copy.BUSY]) {
    if (copy.sameText(text, notice.join(' '))) return notice
  }
  return undefined
}

function TryAgain({
  disabled,
  onClick,
  fine,
  sizes,
}: {
  disabled: boolean
  onClick: () => void
  fine?: string
  sizes: Sizes
}) {
  return (
    <div className="flex flex-col items-start gap-1">
      <button
        type="button"
        disabled={disabled}
        onClick={onClick}
        className="min-h-10 cursor-pointer rounded-full border-[1.5px] border-accent bg-card px-4 py-1.5 font-semibold text-accent hover:bg-accent-soft disabled:cursor-default disabled:opacity-50"
      >
        {copy.TRY_AGAIN}
      </button>
      {fine && <span className={`text-faint ${sizes.fine}`}>{fine}</span>}
    </div>
  )
}

function Notice({ notice, status = false }: { notice: copy.Notice; status?: boolean }) {
  return (
    <p role={status ? 'status' : undefined} className="rounded-xl bg-seg px-3.5 py-2.5 text-ink">
      <NoticeText notice={notice} />
    </p>
  )
}

function NoticeText({ notice: [first, rest] }: { notice: copy.Notice }): ReactNode {
  return (
    <span>
      <b className="font-semibold">{first}</b> {rest}
    </span>
  )
}

function Dot({ delay }: { delay: string }) {
  return <span className="size-2 animate-bounce rounded-full bg-faint" style={{ animationDelay: delay }} />
}

// A counter-clockwise arrow.
function StartOverIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 12a9 9 0 1 0 3-6.7" />
      <path d="M3 4v5h5" />
    </svg>
  )
}
