import { useState } from 'react'
import type { RewriteOutcome } from './rewrite'

// The Level rewrite bar (spec-reader-chat §3.7): above the Method while "With my changes" is on
// and the shown Level has none of the chat's Step changes (`none`) or lost them (`stale`). The
// page decides when it shows and keys it by Level; this runs the rewrite and shows its states.

type Phase = 'idle' | 'running' | 'failed' | 'limit'

export function RewriteBar({
  level,
  limited,
  busy,
  run,
}: {
  /** The shown Level's name: "Beginner". */
  level: string
  /** No messages left (the chat's or the day's limit). */
  limited: boolean
  /** A chat reply is streaming: one call at a time. */
  busy: boolean
  run: () => Promise<RewriteOutcome>
}) {
  const [phase, setPhase] = useState<Phase>('idle')
  const noneLeft = limited || phase === 'limit'
  const rewrite = () => {
    setPhase('running')
    run()
      .then((outcome) => setPhase(outcome.kind === 'done' ? 'idle' : outcome.kind))
      .catch(() => setPhase('failed'))
  }
  return (
    <section
      aria-label="Rewrite the steps"
      className="flex flex-col gap-2 rounded-lg border border-sage-line bg-sage-soft px-4 py-3 text-small text-ink"
    >
      <p>
        Your ingredient and equipment changes are shown. These {level} steps don't have your other changes yet.
      </p>
      {phase === 'running' ? (
        <p role="status" className="flex items-center gap-2 font-medium text-sage">
          <span
            aria-hidden="true"
            className="inline-block size-4 shrink-0 animate-spin rounded-full border-2 border-sage-soft border-t-sage"
          />
          Rewriting the steps for {level}…
        </p>
      ) : (
        <>
          {noneLeft && <p className="text-muted">No messages left to rewrite these steps.</p>}
          {!noneLeft && phase === 'failed' && <p role="alert">Couldn't rewrite these steps. Try again.</p>}
          <div>
            <button
              type="button"
              disabled={noneLeft || busy}
              onClick={rewrite}
              className="rounded-md border border-sage-line bg-card px-3 py-1.5 font-semibold text-sage hover:bg-sage-soft disabled:cursor-not-allowed disabled:opacity-55"
            >
              Rewrite the steps for {level} (1 of your 10 messages)
            </button>
          </div>
        </>
      )}
    </section>
  )
}
