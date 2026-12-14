import { hashKey, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { errorText, type Schemas } from '../../api'
import { hasAuthorSession, SIGNED_OUT_EVENT } from '../../account'
import { queryKeys } from '../../queryKeys'
import { choicesQuery, type ChatRecipe, type Choices, type Level, type LevelState } from '../recipe'
import { chatLevel, clearAnonymous, loadAnonymous } from './anonymousChat'
import { useVisitStaleTime } from '../visit'
import { chatPath, deleteChat, fetchChat, sessionFetch } from './chatApi'

// The Recipe page's side of Recipe chat (spec-reader-chat §3.4, §3.8 to §3.10, §5.2): which
// page is shown (the live Recipe, or the chat's `chat/page` as "Original" or "With my
// changes"), the flip to "With my changes" after hydration, the return-visit and Republish bars,
// and the refetch after each turn. The server render never has any of it: every chat page is
// fetched after mount.

export type ChatView = 'original' | 'changed'
/** Where the chat's page comes from: the signed-in account's open chat, or this tab's blob. */
export type ChatSource = { kind: 'signed-in' } | { kind: 'anonymous'; blob: string }
export type VersionStamp = Schemas['VersionStamp']

export type ChatPageResult = { kind: 'page'; recipe: ChatRecipe } | { kind: 'none' }

/** `GET .../chat/page` (signed in) or `POST .../chat/page` with the blob (anonymous). No chat,
 * a refused token or a blob that can't be read is `none`: the page stays on the Original. */
export async function fetchChatPage(
  slug: string,
  source: ChatSource,
  choices: Choices,
  view: ChatView,
  signal?: AbortSignal,
): Promise<ChatPageResult> {
  const { level, factor, grams } = choices
  let response: Response
  if (source.kind === 'signed-in') {
    const query = new URLSearchParams({ level, scale: String(factor), grams: String(grams), view })
    response = await sessionFetch(chatPath(slug, `/page?${query}`), { signal })
  } else {
    response = await fetch(chatPath(slug, '/page'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ blob: source.blob, level, scale: factor, grams, view }),
      signal,
    })
  }
  if ([400, 401, 403, 404].includes(response.status)) return { kind: 'none' }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => undefined)
    throw new Error(errorText(body, response.status))
  }
  return { kind: 'page', recipe: (await response.json()) as ChatRecipe }
}

/** "14 Dec": a Version's publish date as the Republish bar says it (§3.8). */
export function dayMonth(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return `${date.getDate()} ${MONTHS[date.getMonth()]}`
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** The chat's source now: the session's chat, else this tab's blob. */
function currentSource(signedIn: boolean, slug: string): ChatSource | undefined {
  if (signedIn) return { kind: 'signed-in' }
  const blob = loadAnonymous(slug)?.blob
  return blob ? { kind: 'anonymous', blob } : undefined
}

export type ChatPageState = {
  /** The chat page to show in place of the live one, or undefined for the live page. */
  page: ChatRecipe | undefined
  /** Which view `page` is: the marks and the chat's timers show only for `changed`. */
  pageView: ChatView | undefined
  /** A chat page for the choices on screen is on its way. */
  busy: boolean
  /** The chat page for the choices asked for failed to load; the one shown stays (`shownChoices`). */
  switchFailed: boolean
  /** The choices of the page on screen after a failed switch, for the controls. */
  shownChoices: Choices | undefined
  /** Before asking for `choices`: one that failed is tried again. */
  retry: (choices: Choices) => void
  /** The chat has Chat edits: the toggle shows. */
  hasEdits: boolean
  view: ChatView
  setView: (view: ChatView) => void
  /** The return-visit bar (§3.9): shown after the flip on a return visit. */
  returning: boolean
  /** The live Version's publish date ("14 Dec") when it is newer than the chat's (§3.8). */
  republishedOn: string | undefined
  /** The shown Level's state, for the Level rewrite bar (§3.7). */
  levelState: (level: Level) => LevelState | undefined
  source: ChatSource | undefined
  /** After every reply, restore and Start over: the chat page is fetched again. */
  refresh: () => void
  /** "Start over on the updated recipe": clears the chat (DELETE, or this tab's copy). */
  startOver: () => Promise<void>
}

/**
 * The chat page for the Reader's choices. `flipTo` moves the page to the Level a returning chat
 * was made at.
 */
export function useChatPage(slug: string, choices: Choices, flipTo: (level: Level) => void): ChatPageState {
  const queryClient = useQueryClient()
  const staleTime = useVisitStaleTime()
  const [signedIn, setSignedIn] = useState(false)
  const [source, setSourceState] = useState<ChatSource>()
  const [hasEdits, setHasEdits] = useState(false)
  const [view, setView] = useState<ChatView>('changed')
  const [returning, setReturning] = useState(false)
  const [stamps, setStamps] = useState<{ version: VersionStamp; live: VersionStamp }>()
  const [levelStates, setLevelStates] = useState<Record<string, LevelState>>()
  // The last chat page to arrive, and its view: it stays shown while another is on its way, and
  // if that one fails.
  const [last, setLast] = useState<{ recipe: ChatRecipe; view: ChatView }>()

  // The source a fetch uses is the newest one, even before the render that follows a turn.
  const sourceNow = useRef<ChatSource>(undefined)
  const setSource = useCallback((next: ChatSource | undefined) => {
    sourceNow.current = next
    setSourceState(next)
  }, [])
  const choicesNow = useRef(choices)
  useEffect(() => {
    choicesNow.current = choices
  }, [choices])
  const flip = useRef(flipTo)
  useEffect(() => {
    flip.current = flipTo
  }, [flipTo])
  const hadEdits = useRef(false)
  useEffect(() => {
    hadEdits.current = hasEdits
  }, [hasEdits])

  const keep = useCallback((recipe: ChatRecipe) => {
    setHasEdits(recipe.has_edits)
    setLevelStates(recipe.level_states)
    setStamps({ version: recipe.version, live: recipe.live_version })
  }, [])

  const forget = useCallback(() => {
    setSource(undefined)
    setHasEdits(false)
    setReturning(false)
    setStamps(undefined)
    setLevelStates(undefined)
    setLast(undefined)
    queryClient.removeQueries({ queryKey: queryKeys.chatPages(slug) })
  }, [queryClient, slug, setSource])

  // One chat page, with what it says about the chat kept for the bars. No chat any more (a
  // refused token, an unreadable blob) goes back to the live Recipe.
  const chatPageQuery = useCallback(
    (at: Choices, pageView: ChatView) => ({
      queryKey: queryKeys.chatPage(slug, pageView, choicesQuery(at)),
      queryFn: async ({ signal }: { signal: AbortSignal }): Promise<ChatPageResult> => {
        const from = sourceNow.current
        const result: ChatPageResult = from ? await fetchChatPage(slug, from, at, pageView, signal) : { kind: 'none' }
        if (result.kind === 'none') forget()
        else keep(result.recipe)
        return result
      },
      staleTime,
      // Kept until the next turn (or Start over, or signing out), however long ago it was shown.
      gcTime: Infinity,
    }),
    [slug, staleTime, forget, keep],
  )

  // After hydration (§3.10): a signed-in person's open chat, or this tab's, with edits, opens
  // "With my changes" at the Level the edits were made, with the return-visit bar.
  useEffect(() => {
    const controller = new AbortController()
    if (hasAuthorSession()) {
      // A browser fact read after mount, as `AuthorEdit` does.
      // eslint-disable-next-line react/set-state-in-effect
      setSignedIn(true)
      fetchChat(slug, controller.signal)
        .then((found) => {
          if (controller.signal.aborted || found.kind !== 'chat') return
          const { state, version, live_version } = found.chat
          setSource({ kind: 'signed-in' })
          setStamps({ version, live: live_version })
          setLevelStates(state.level_states)
          if (state.has_edits) {
            setHasEdits(true)
            setView('changed')
            setReturning(true)
            flip.current(state.level)
          }
        })
        .catch(() => {
          // No chat restored: the page stays the live Original.
        })
    } else {
      const kept = loadAnonymous(slug)
      if (kept?.blob) {
        setSource({ kind: 'anonymous', blob: kept.blob })
        const level = chatLevel(kept)
        if (kept.editLevel && level) {
          setHasEdits(true)
          setView('changed')
          setReturning(true)
          flip.current(level)
        }
      }
    }
    return () => controller.abort()
  }, [slug, setSource])

  // Signing out goes back to the live Original (§3.10).
  useEffect(() => {
    const signedOut = () => {
      setSignedIn(false)
      forget()
    }
    window.addEventListener(SIGNED_OUT_EVENT, signedOut)
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signedOut)
  }, [forget])

  const on = source !== undefined && hasEdits
  // While the toggle is on, every Level, Scale or grams change fetches that page (§5.2); each one
  // loaded is kept until the next turn.
  const query = useQuery({ ...chatPageQuery(choices, view), enabled: on })
  const wanted = on && query.data?.kind === 'page' ? query.data.recipe : undefined
  const failed = on && wanted === undefined && query.isError
  if (wanted && (last?.recipe !== wanted || last.view !== view)) setLast({ recipe: wanted, view })

  // After every turn, restore and Start over: the chat page "With my changes" at the choices on
  // screen is fetched again, and the pages kept from before it are dropped (the one on screen, if
  // it isn't that one, is asked for again).
  const refresh = useCallback(() => {
    const next = currentSource(signedIn || hasAuthorSession(), slug)
    if (!next) {
      forget()
      return
    }
    setSource(next)
    const fresh = chatPageQuery(choicesNow.current, 'changed')
    const pages = queryKeys.chatPages(slug)
    const freshHash = hashKey(fresh.queryKey)
    void (async () => {
      // A page asked for before the turn must not answer for after it.
      await queryClient.cancelQueries({ queryKey: pages })
      queryClient.removeQueries({ queryKey: pages, type: 'inactive' })
      try {
        const result = await queryClient.fetchQuery({ ...fresh, staleTime: 0 })
        if (result.kind === 'none') return
        // The first edits of a chat show at once, "With my changes".
        if (result.recipe.has_edits && !hadEdits.current) setView('changed')
        if (!result.recipe.has_edits) setReturning(false)
      } finally {
        // The page on screen, if it isn't that one, is asked for again even when that one failed:
        // its own request was cancelled above.
        await queryClient.invalidateQueries({ queryKey: pages, predicate: (q) => q.queryHash !== freshHash })
      }
    })().catch(() => {
      // The page stays as it was; the next choice change asks again.
    })
  }, [signedIn, slug, forget, setSource, chatPageQuery, queryClient])

  const retry = useCallback(
    (next: Choices) => {
      // Asking again for the choice that failed tries it again (another one that failed is asked
      // again as it comes back on screen).
      if (failed && choicesQuery(next) === choicesQuery(choices)) void query.refetch()
    },
    [failed, choices, query],
  )

  const startOver = useCallback(async () => {
    if (source?.kind === 'signed-in') await deleteChat(slug)
    else clearAnonymous(slug)
    forget()
  }, [source, slug, forget])

  const page = on ? (wanted ?? last?.recipe) : undefined
  const switchFailed = failed && page !== undefined
  const republished = on && stamps !== undefined && stamps.live.number > stamps.version.number
  return {
    page,
    pageView: page ? (wanted ? view : last?.view) : undefined,
    busy: on && wanted === undefined && !failed,
    switchFailed,
    shownChoices: switchFailed && page ? { level: page.level, factor: page.factor, grams: page.grams } : undefined,
    retry,
    hasEdits: on,
    view,
    setView,
    returning: on && returning,
    republishedOn: republished ? dayMonth(stamps.live.published_at) : undefined,
    levelState: (level) => levelStates?.[level],
    source,
    refresh,
    startOver,
  }
}
