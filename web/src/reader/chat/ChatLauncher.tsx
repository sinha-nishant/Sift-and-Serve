import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { hasAuthorSession, SIGNED_OUT_EVENT } from '../../account'
import type { Factor, Level, ReaderRecipe } from '../recipe'
import { hasAnonymousChat, loadAnonymous } from './anonymousChat'
import { fetchConfig, type ChatConfig } from './chatApi'
import { ChatGlyph } from './ChatGlyph'
import * as copy from './copy'
import { CORNER_BUTTON_HEIGHT, CORNER_GAP, useChatLayout, useTimerBarHeight } from './layout'
import { lastReply } from './messages'
import type { ChatSummary, OutsideTurn } from './useRecipeChat'

// What opens Recipe chat (spec-reader-chat §3.1): the corner button on a laptop, the peek bar on
// a phone. Small and not lazy: it asks `GET .../chat/config` after hydration and shows nothing
// until the answer says chat is on (so the server's HTML never has it). The panel, with `ai` and
// `@ai-sdk/react`, loads only once the Reader opens chat, or right away for a signed-in session or
// a chat kept in this tab, so it can restore it.

const ChatPanel = lazy(() => import('./ChatPanel').then((module) => ({ default: module.ChatPanel })))

export type ChatLauncherProps = {
  recipe: ReaderRecipe
  level: Level
  factor: Factor
  /** "Switch to 2×": the page's Scale control moves. */
  switchScale: (factor: Factor) => void
  /** After every reply, restore and Start over (slice 13 re-fetches `chat/page`). */
  onChatChanged?: () => void
  /** Each new number opens the panel: the page bars' "Open the chat". */
  openRequest?: number
  /** Each new number starts the panel afresh: after the page's "Start over on the updated recipe". */
  resetKey?: number
  /** The chat's state for the page: the Level rewrite bar reads the limits and whether a reply streams. */
  onSummary?: (summary: ChatSummary) => void
  /** A call the page made outside the log (a Level rewrite): its counts, and this tab's new blob. */
  outside?: OutsideTurn
}

type Answer = { kind: 'config'; config: ChatConfig } | { kind: 'refused'; detail: string }

export function ChatLauncher({
  recipe,
  level,
  factor,
  switchScale,
  onChatChanged,
  openRequest = 0,
  resetKey = 0,
  onSummary,
  outside,
}: ChatLauncherProps) {
  const slug = recipe.slug
  const [answer, setAnswer] = useState<Answer>()
  const [open, setOpen] = useState(false)
  const [panelWanted, setPanelWanted] = useState(false)
  const [signedIn, setSignedIn] = useState(false)
  const [summary, setSummary] = useState<ChatSummary>({ hasChat: false, lastReply: '', limited: false, busy: false })
  const summarize = useCallback(
    (next: ChatSummary) => {
      setSummary(next)
      onSummary?.(next)
    },
    [onSummary],
  )
  const layout = useChatLayout()
  const bottom = useTimerBarHeight()
  const opener = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchConfig(slug, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return
        setAnswer(result)
        const session = hasAuthorSession()
        setSignedIn(session)
        const kept = session ? undefined : loadAnonymous(slug)
        if (kept) {
          setSummary((now) => ({ ...now, hasChat: kept.messages.length > 0, lastReply: lastReply(kept.messages) }))
        }
        // Restore a signed-in chat, or one kept in this tab, without waiting for a click.
        if (session || hasAnonymousChat(slug)) setPanelWanted(true)
      })
      .catch(() => {
        // No chat here: the page is as it always was.
      })
    return () => controller.abort()
  }, [slug])

  useEffect(() => {
    const signedOut = () => setSignedIn(false)
    window.addEventListener(SIGNED_OUT_EVENT, signedOut)
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signedOut)
  }, [])

  // The page bars' "Open the chat".
  useEffect(() => {
    if (openRequest === 0) return
    // A request from outside the launcher, as a click on the corner button would be.
    // eslint-disable-next-line react/set-state-in-effect
    setPanelWanted(true)
    setOpen(true)
  }, [openRequest])

  const shown = answer !== undefined && (answer.kind === 'refused' || answer.config.available)
  const close = useCallback(() => {
    setOpen(false)
    // Back to what opened it, once it is drawn again.
    requestAnimationFrame(() => opener.current?.focus())
  }, [])

  if (!shown) return null
  const config = answer.kind === 'config' ? answer.config : undefined
  const refused = answer.kind === 'refused' ? answer.detail : undefined
  const openPanel = () => {
    setPanelWanted(true)
    setOpen(true)
  }

  return (
    <>
      {!open && layout === 'corner' && (
        // 24 px from the corner, or 24 px above the Step timer bar while timers run.
        <button
          ref={opener}
          type="button"
          onClick={openPanel}
          style={{ bottom: bottom + CORNER_GAP }}
          className="fixed right-6 z-30 inline-flex min-h-12 cursor-pointer items-center gap-2 rounded-full border border-line-strong bg-card pr-5 pl-4 text-[15px] font-semibold whitespace-nowrap text-accent shadow-lg hover:bg-accent-soft"
        >
          <ChatGlyph />
          {copy.TITLE}
          {summary.hasChat && <span role="img" aria-label={copy.HAS_CHAT} className="size-2 rounded-full bg-sage" />}
        </button>
      )}
      {!open && layout === 'sheet' && (
        <button
          ref={opener}
          type="button"
          onClick={openPanel}
          style={{ bottom }}
          className="fixed inset-x-0 z-30 flex cursor-pointer flex-col items-stretch gap-1 rounded-t-[20px] border border-b-0 border-line-strong bg-card px-4 pt-2 pb-3 text-left shadow-[0_-6px_18px_rgba(29,36,64,0.10)]"
        >
          <span aria-hidden="true" className="mx-auto mb-1 h-1 w-10 rounded-full bg-line-strong" />
          <span className="flex items-center gap-2 text-[14px] font-semibold text-ink">
            <ChatGlyph />
            {copy.TITLE}
          </span>
          {summary.lastReply && <span className="truncate text-[12px] text-muted">{summary.lastReply}</span>}
        </button>
      )}
      {/* On a laptop, room after the footer (and after the Step timer bar's own spacer) so the
          page's end scrolls clear of the corner button. In the body, as the launcher sits in the
          Recipe, above the footer. */}
      {layout === 'corner' &&
        createPortal(
          <div aria-hidden="true" data-testid="corner-spacer" style={{ height: CORNER_GAP + CORNER_BUTTON_HEIGHT }} />,
          document.body,
        )}
      {/* The page's end scrolls clear of the peek bar. */}
      {layout === 'sheet' && <div aria-hidden="true" data-testid="peek-spacer" className="h-20" />}
      {panelWanted && (
        <Suspense fallback={null}>
          <ChatPanel
            key={resetKey}
            recipe={recipe}
            level={level}
            factor={factor}
            switchScale={switchScale}
            config={config}
            refused={refused}
            signedIn={signedIn}
            open={open}
            layout={layout}
            bottom={bottom}
            onClose={close}
            onSummary={summarize}
            onChatChanged={onChatChanged}
            outside={outside}
          />
        </Suspense>
      )}
    </>
  )
}
