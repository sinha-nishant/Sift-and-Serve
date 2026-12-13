import { useChat } from '@ai-sdk/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { SIGNED_OUT_EVENT } from '../../account'
import type { Factor, Level } from '../recipe'
import { clearAnonymous, loadAnonymous, saveAnonymous, type AnonymousChat } from './anonymousChat'
import { deleteChat, fetchChat, type ChatConfig } from './chatApi'
import { CHAT_LIMIT } from './copy'
import { countsOf, dataOf, lastReply, textOf, type ChatCounts, type ChatMessage } from './messages'
import { ChatRefusal, chatTransport, type SendContext } from './transport'

// One Recipe chat in the panel (spec-reader-chat §3.3, §3.9, §3.10, §5): `useChat` with an
// explicit id and our transport, restored from the API for a signed-in person or from this tab's
// `sessionStorage` for an anonymous Reader, with the counts, the limits, Try again
// (`regenerate()`), Start over, and a reset to an empty anonymous chat on sign-out.

export type ChatLimit = { kind: 'chat' } | { kind: 'day'; hours: number | null }

/** A reply that ended badly: refused before its stream (JSON), or cut during it. */
export type ChatProblem = { kind: 'refused'; refusal: ChatRefusal } | { kind: 'interrupted'; text: string }

/** For the launcher and the page: the corner button's dot, the peek bar's last reply, and, for the
 * Level rewrite bar, whether a limit is reached (or the chat ended) and whether a reply streams. */
export type ChatSummary = { hasChat: boolean; lastReply: string; limited: boolean; busy: boolean }

/** A call the page made outside the log (a Level rewrite, §3.7): each new `n` is one, with the
 * counts it ended on. An anonymous chat's new blob is already in this tab's storage. */
export type OutsideTurn = { n: number; counts?: ChatCounts }

export type RecipeChatOptions = {
  slug: string
  /** Whether this browser holds a session (`hasAuthorSession()`) when the panel loads. */
  signedIn: boolean
  /** What the Reader is looking at, sent with each call. */
  level: Level
  scale: Factor
  config: ChatConfig | undefined
  /** A refused token on `chat/config` (§5.1): its `detail`. */
  refused?: string
  /** After every reply, restore and Start over: the page re-fetches `chat/page` (slice 13). */
  onChatChanged?: () => void
  /** The corner button's dot and the peek bar's last reply. */
  onSummary?: (summary: ChatSummary) => void
  /** A typed message refused before its stream goes back into the message box. */
  onRestoreDraft?: (text: string) => void
  outside?: OutsideTurn
}

export function useRecipeChat({
  slug,
  signedIn: signedInAtLoad,
  level,
  scale,
  config,
  refused: refusedConfig,
  onChatChanged,
  onSummary,
  onRestoreDraft,
  outside,
}: RecipeChatOptions) {
  const [signedIn, setSignedIn] = useState(signedInAtLoad)
  // A new Chat for each new chat (Start over, sign-out): `useChat` keeps one per id.
  const [epoch, setEpoch] = useState(0)
  const [loading, setLoading] = useState(signedInAtLoad)
  const [refusedChat, setRefusedChat] = useState<string>()
  const [savedCounts, setSavedCounts] = useState<ChatCounts>()
  // The last counts seen, for the day's count after Start over.
  const [dayKept, setDayKept] = useState<ChatCounts>()
  const [problem, setProblem] = useState<ChatProblem>()
  const [limitHit, setLimitHit] = useState<ChatLimit>()
  const [expired, setExpired] = useState(false)
  // Whether the chat has a completed turn: until it has, a message needs Turnstile (§10.1).
  const [turnDone, setTurnDone] = useState(false)
  const [turnstile, setTurnstileState] = useState<string>()

  // What the transport reads when it sends; refs so the one transport sees the latest.
  const anonymous = useRef<AnonymousChat>({ messages: [] })
  const page = useRef({ level, scale, signedIn })
  useEffect(() => {
    page.current = { level, scale, signedIn }
  }, [level, scale, signedIn])
  // A Turnstile token is good for one call: a send takes it, and the transport sends it.
  const token = useRef<string>(undefined)
  const sending = useRef<string>(undefined)
  const sentLevel = useRef<Level>(level)
  const lastAction = useRef<'send' | 'regenerate'>('send')
  const transport = useMemo(
    () =>
      chatTransport(slug, (): SendContext => {
        const { level: shown, scale: at, signedIn: hasSession } = page.current
        sentLevel.current = shown
        const turnstileToken = sending.current
        sending.current = undefined
        return {
          level: shown,
          scale: at,
          turnstile: turnstileToken,
          blob: hasSession ? undefined : anonymous.current.blob,
          chatKey: hasSession ? undefined : anonymous.current.chatKey,
        }
      }),
    [slug],
  )
  const setTurnstile = useCallback((fresh: string | undefined) => {
    token.current = fresh
    setTurnstileState(fresh)
  }, [])

  const chat = useChat<ChatMessage>({
    id: `${slug}#${epoch}`,
    transport,
    onData: (part) => {
      if (part.type === 'data-chat-state') anonymous.current.blob = (part.data as { blob: string }).blob
    },
    onFinish: ({ message, messages, isError, isAbort }) => {
      const key = message.metadata?.chat_key
      if (key) anonymous.current.chatKey = key
      if (!isError && !isAbort) {
        setTurnDone(true)
        if (!signedIn) {
          const kept = anonymous.current
          kept.messages = messages
          kept.firstLevel ??= sentLevel.current
          if (dataOf(message, 'chat-edits')) kept.editLevel = sentLevel.current
          saveAnonymous(slug, kept)
        }
      } else if (!signedIn && key) {
        saveAnonymous(slug, anonymous.current)
      }
      onChatChanged?.()
    },
  })
  const { messages, status, error, setMessages, clearError } = chat

  // A signed-in person's open chat, or this tab's anonymous one, after mount.
  useEffect(() => {
    if (signedIn) {
      const controller = new AbortController()
      fetchChat(slug, controller.signal)
        .then((found) => {
          if (found.kind === 'refused') setRefusedChat(found.detail)
          if (found.kind === 'chat') {
            setMessages(found.chat.messages as unknown as ChatMessage[])
            setSavedCounts(found.chat.state.counts)
            setTurnDone(found.chat.messages.length > 0)
            onChatChanged?.()
          }
        })
        .catch(() => {
          // Not restored: the panel starts empty; the next message reuses the server's chat.
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoading(false)
        })
      return () => controller.abort()
    }
    const kept = loadAnonymous(slug)
    if (kept) {
      anonymous.current = kept
      setMessages(kept.messages)
      setTurnDone(kept.blob !== undefined)
    }
    return undefined
    // Once per chat: a reset to anonymous starts empty, with nothing kept.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, signedInAtLoad])

  const reset = useCallback(() => {
    anonymous.current = { messages: [] }
    setEpoch((n) => n + 1)
    setProblem(undefined)
    setLimitHit((now) => (now?.kind === 'day' ? now : undefined))
    setExpired(false)
    setTurnDone(false)
    token.current = undefined
    setTurnstileState(undefined)
  }, [])

  // Signing out in the header: an empty anonymous chat, nothing carried over (§3.10).
  useEffect(() => {
    const signedOut = () => {
      setSignedIn(false)
      setRefusedChat(undefined)
      setSavedCounts(undefined)
      setDayKept(undefined)
      setLoading(false)
      clearAnonymous(slug)
      reset()
    }
    window.addEventListener(SIGNED_OUT_EVENT, signedOut)
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signedOut)
  }, [slug, reset])

  // A reply that failed: refused before its stream, or cut during it.
  useEffect(() => {
    if (!error) return
    if (error instanceof ChatRefusal) {
      const last = messages.at(-1)
      if (lastAction.current === 'send' && last?.role === 'user') {
        setMessages(messages.slice(0, -1))
        if (!last.metadata?.tap) onRestoreDraft?.(textOf(last))
      }
      if (error.limitKind === 'chat') setLimitHit({ kind: 'chat' })
      else if (error.limitKind === 'day') setLimitHit({ kind: 'day', hours: error.nextFreeInHours ?? null })
      else if (error.code === 'chat_expired') setExpired(true)
      else setProblem({ kind: 'refused', refusal: error })
    } else {
      // The partial reply is dropped (§3.3); Try again resends.
      const last = messages.at(-1)
      if (last?.role === 'assistant') setMessages(messages.slice(0, -1))
      setProblem({ kind: 'interrupted', text: error.message })
    }
    clearError()
    // Once per error.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [error])

  const busy = status === 'submitted' || status === 'streaming'

  const fromConfig: ChatCounts | undefined =
    config && config.day_limit !== null
      ? {
          chat_used: 0,
          chat_limit: CHAT_LIMIT,
          day_used: config.day_used,
          day_limit: config.day_limit,
          next_free_in_hours: config.next_free_in_hours,
        }
      : config
        ? { chat_used: null, chat_limit: null, day_used: null, day_limit: null, next_free_in_hours: null }
        : undefined
  // The newest counts: a reply's, the restored chat's, else (before a first message) the day's
  // with "0 of 10 in this chat", from the last counts seen or from `chat/config`.
  const known = countsOf(messages) ?? savedCounts
  const knownKey = known ? JSON.stringify(known) : ''
  useEffect(() => {
    if (knownKey) setDayKept(JSON.parse(knownKey) as ChatCounts)
  }, [knownKey])
  // A Level rewrite's counts, until a reply brings newer ones.
  const [override, setOverride] = useState<{ counts: ChatCounts; base: string }>()
  const outsideN = outside?.n ?? 0
  useEffect(() => {
    if (outsideN === 0 || !outside) return
    // The rewrite's blob, so the next message carries its Steps.
    if (!signedIn) {
      const kept = loadAnonymous(slug)
      if (kept?.blob) anonymous.current.blob = kept.blob
    }
    // eslint-disable-next-line react/set-state-in-effect
    if (outside.counts) setOverride({ counts: outside.counts, base: knownKey })
    // Once per outside call.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [outsideN])
  const latest = override && override.base === knownKey ? override.counts : known
  const counts = latest ?? (dayKept ? { ...dayKept, chat_used: dayKept.chat_used === null ? null : 0 } : fromConfig)
  // The Admin is exempt from both limits and sees no counter (§10.1).
  const admin = counts !== undefined && (counts.chat_limit === null || counts.day_limit === null)

  const limit = limitHit ?? limitOf(counts, admin)

  const lastText = lastReply(messages)
  const hasChat = messages.length > 0
  const limited = limit !== undefined || expired
  useEffect(() => {
    onSummary?.({ hasChat, lastReply: lastText, limited, busy })
  }, [hasChat, lastText, limited, busy, onSummary])

  const send = useCallback(
    (text: string, tap = false) => {
      lastAction.current = 'send'
      sending.current = token.current
      token.current = undefined
      setProblem(undefined)
      void chat.sendMessage({ text, metadata: tap ? { tap: true } : undefined })
      setTurnstileState(undefined) // each token is good for one call
    },
    [chat],
  )

  const tryAgain = useCallback(() => {
    lastAction.current = 'regenerate'
    sending.current = token.current
    token.current = undefined
    setProblem(undefined)
    void chat.regenerate()
    setTurnstileState(undefined)
  }, [chat])

  const startOver = useCallback(async () => {
    if (signedIn) await deleteChat(slug)
    else clearAnonymous(slug)
    setSavedCounts(undefined)
    // The day's count carries on; the chat's starts again.
    setLimitHit((now) => (now?.kind === 'day' ? now : undefined))
    reset()
    onChatChanged?.()
  }, [signedIn, slug, reset, onChatChanged])

  return {
    messages,
    status,
    busy,
    loading,
    signedIn,
    refused: refusedConfig ?? refusedChat,
    problem,
    limit,
    expired,
    counts: admin ? undefined : counts,
    needsTurnstile: !turnDone && Boolean(config?.siteKey),
    turnstile,
    setTurnstile,
    send,
    tap: (option: string) => send(option, true),
    tryAgain,
    startOver,
  }
}

export type RecipeChat = ReturnType<typeof useRecipeChat>

function limitOf(counts: ChatCounts | undefined, admin: boolean): ChatLimit | undefined {
  if (!counts || admin) return undefined
  if (counts.day_used !== null && counts.day_limit !== null && counts.day_used >= counts.day_limit)
    return { kind: 'day', hours: counts.next_free_in_hours }
  if (counts.chat_used !== null && counts.chat_limit !== null && counts.chat_used >= counts.chat_limit)
    return { kind: 'chat' }
  return undefined
}
