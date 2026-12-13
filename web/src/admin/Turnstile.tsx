import { useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react'
import { secondaryButtonClass } from '../buttons'

// Cloudflare Turnstile (spec §12): Supabase Auth's CAPTCHA on the sign-in page, and the check on
// each demo run (/recipes/demo, spec §6). Only those pages render this, and only when the server
// gives a site key, so the script never loads on Reader pages.
// Managed mode (set on the widget in Cloudflare), drawn with `appearance: 'interaction-only'`: the
// widget stays hidden and only appears when Cloudflare needs the visitor to click.

export const TURNSTILE_SCRIPT = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'

// The parts of Cloudflare's `window.turnstile` used here.
type RenderOptions = {
  sitekey: string
  appearance: 'always' | 'execute' | 'interaction-only'
  callback: (token: string) => void
  'error-callback': (code: string) => boolean
  'expired-callback': () => void
  'timeout-callback': () => void
}
export type TurnstileApi = {
  render: (container: HTMLElement, options: RenderOptions) => string | undefined
  reset: (widgetId: string) => void
  remove: (widgetId: string) => void
}

declare global {
  interface Window {
    turnstile?: TurnstileApi
  }
}

let script: Promise<TurnstileApi> | undefined

function loadTurnstile(): Promise<TurnstileApi> {
  if (window.turnstile) return Promise.resolve(window.turnstile)
  script ??= new Promise<TurnstileApi>((resolve, reject) => {
    const element = document.createElement('script')
    element.src = TURNSTILE_SCRIPT
    element.async = true
    element.onload = () => {
      if (window.turnstile) resolve(window.turnstile)
      else reject(new Error('Turnstile did not start'))
    }
    element.onerror = () => {
      element.remove()
      reject(new Error("Turnstile's script didn't load"))
    }
    document.head.append(element)
  }).catch((error: unknown) => {
    script = undefined // let a retry load it again
    throw error
  })
  return script
}

export type TurnstileHandle = {
  // Clears the widget for a new token: each token is good for one attempt only.
  reset: () => void
}

type Problem = '' | 'error' | 'expired' | 'unavailable'

const messages: Record<Exclude<Problem, ''>, string> = {
  error: "The check that you're not a bot failed.",
  expired: "The check that you're not a bot expired.",
  unavailable: "The check that you're not a bot didn't load.",
}

export function Turnstile({
  siteKey,
  onToken,
  ref,
  problemClassName = '',
}: {
  siteKey: string
  // Extra classes for the message and Try again shown when the check fails (Recipe chat's corner
  // card gives them back the side padding the widget takes).
  problemClassName?: string
  // A fresh token, or undefined when there is none to send (expired, failed or used).
  onToken: (token: string | undefined) => void
  ref?: Ref<TurnstileHandle>
}) {
  const container = useRef<HTMLDivElement>(null)
  const widget = useRef<{ api: TurnstileApi; id: string }>(undefined)
  const [problem, setProblem] = useState<Problem>('')
  const [attempt, setAttempt] = useState(0)
  // The latest callback, so a new function from the parent doesn't re-render the widget.
  const tokenCallback = useRef(onToken)
  useEffect(() => {
    tokenCallback.current = onToken
  })

  useImperativeHandle(ref, () => ({
    reset: () => {
      tokenCallback.current(undefined)
      if (widget.current) widget.current.api.reset(widget.current.id)
    },
  }))

  useEffect(() => {
    let cancelled = false
    loadTurnstile()
      .then((api) => {
        if (cancelled || !container.current) return
        const id = api.render(container.current, {
          sitekey: siteKey,
          // Hidden unless Cloudflare needs the visitor to click: most never see the widget.
          appearance: 'interaction-only',
          callback: (token) => {
            setProblem('')
            tokenCallback.current(token)
          },
          'error-callback': () => {
            setProblem('error')
            tokenCallback.current(undefined)
            return true // handled: Cloudflare doesn't throw
          },
          'expired-callback': () => {
            setProblem('expired')
            tokenCallback.current(undefined)
          },
          'timeout-callback': () => {
            setProblem('expired')
            tokenCallback.current(undefined)
          },
        })
        if (id === undefined) setProblem('unavailable')
        else widget.current = { api, id }
      })
      .catch(() => {
        if (!cancelled) setProblem('unavailable')
      })
    return () => {
      cancelled = true
      if (widget.current) widget.current.api.remove(widget.current.id)
      widget.current = undefined
      tokenCallback.current(undefined)
    }
  }, [siteKey, attempt])

  return (
    <div>
      <div ref={container} />
      {problem && (
        <div className={`text-sm text-warn ${problemClassName}`}>
          <p>{messages[problem]}</p>
          <button
            type="button"
            className={`mt-2 ${secondaryButtonClass}`}
            onClick={() => {
              setProblem('')
              setAttempt((n) => n + 1)
            }}
          >
            Try again
          </button>
        </div>
      )}
    </div>
  )
}
