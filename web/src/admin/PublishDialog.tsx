import { Description, Dialog, DialogBackdrop, DialogPanel, DialogTitle } from '@headlessui/react'
import { useEffect, useRef, useState } from 'react'
import { BASE_PATH } from '../basePath'
import { buttonClass, secondaryButtonClass } from '../buttons'

// The Publish dialog: a Publish used to change only a badge and a panel, easy to miss. Now a
// dialog opens on Publish, says "Publishing…" while FastAPI works, then that the Recipe is live,
// with its photo, a link to the Reader's page and Copy link. A refused Publish closes it, and
// the Publish step shows why, as before.

export type PublishShown =
  | { kind: 'publishing'; title: string }
  | { kind: 'live'; title: string; slug: string; photo: string | null; changes: boolean }

export function PublishDialog({
  shown,
  onDone,
  inline = false,
}: {
  shown: PublishShown
  onDone: () => void
  /** For design canvases (DialogFrame): no scroll lock, inert page or focus moves. */
  inline?: boolean
}) {
  const view = useRef<HTMLAnchorElement>(null)
  const [copied, setCopied] = useState<'' | 'copied' | 'failed'>('')
  const live = shown.kind === 'live'

  // Once live, focus goes to View the Recipe (while publishing there was nothing to press).
  useEffect(() => {
    if (live && !inline) view.current?.focus()
  }, [live, inline])

  const path = live ? `${BASE_PATH}/${shown.slug}` : ''

  async function copy() {
    try {
      await navigator.clipboard.writeText(`${window.location.origin}${path}`)
      setCopied('copied')
    } catch {
      setCopied('failed')
    }
  }

  return (
    // Escape and a click outside close it once the Recipe is live; while publishing there's
    // nothing to close yet.
    <Dialog open onClose={live ? onDone : () => {}} __demoMode={inline} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-black/60" />
      <div className="fixed inset-0 grid place-items-center overflow-y-auto p-4">
        <DialogPanel className="flex w-full max-w-sm flex-col items-center gap-4 rounded-card border border-line bg-card p-6 text-center text-sm shadow-lg outline-none">
          {shown.kind === 'publishing' ? (
            <div role="status" className="flex flex-col items-center gap-3 py-6">
              <span
                aria-hidden="true"
                data-testid="spinner"
                className="inline-block size-10 animate-spin rounded-full border-4 border-line-strong border-t-accent"
              />
              <DialogTitle as="h2" className="font-display text-xl font-bold">
                Publishing…
              </DialogTitle>
              <Description className="text-muted">{shown.title} goes live in a moment.</Description>
            </div>
          ) : (
            <>
              {shown.photo && (
                <img src={shown.photo} alt="" className="size-28 rounded-card bg-photo object-cover" />
              )}
              <div className="space-y-1">
                <DialogTitle as="h2" className="font-display text-2xl leading-tight font-bold">
                  {shown.changes ? `Your changes to ${shown.title} are live` : `${shown.title} is live`}
                </DialogTitle>
                <Description className="text-muted">Readers can open it now at {path}.</Description>
              </div>
              <div className="flex w-full flex-col gap-2">
                {/* A full page load, so the Reader's page is read fresh from the server. */}
                <a ref={view} href={path} className={`${buttonClass} w-full justify-center`}>
                  View the Recipe
                </a>
                <button
                  type="button"
                  className={`${secondaryButtonClass} w-full justify-center`}
                  onClick={() => void copy()}
                >
                  {copied === 'copied' ? 'Link copied' : 'Copy link'}
                </button>
                {copied === 'failed' && (
                  <p role="alert" className="text-muted">
                    Couldn’t copy here. The link is {window.location.origin}
                    {path}
                  </p>
                )}
                <button type="button" className="min-h-11 font-semibold text-accent" onClick={onDone}>
                  Done
                </button>
              </div>
            </>
          )}
        </DialogPanel>
      </div>
    </Dialog>
  )
}
