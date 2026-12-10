import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { BASE_PATH } from '../basePath'
import { pasteLength, type Draft } from './drafts'
import { errorMessage } from './signIn'
import { cardButtonClass, cardSecondaryButtonClass } from '../buttons'
import { ErrorText } from './ui'

// Pending changes (spec §7): a published Recipe's edits, kept apart from the live Recipe that
// Readers keep seeing until "Publish changes". "Discard changes" drops them; "Paste" starts the
// Working copy over from new text, which Processing reads again.
/** A published Recipe's pending changes: Discard changes, or paste new text to start over. */
export function PendingChanges({
  draft,
  onDiscard,
  onPaste,
  onPasted,
}: {
  draft: Draft
  /** Sends "Discard changes"; the page shows the answer. */
  onDiscard: () => Promise<unknown>
  /** Sends new text, which starts the pending changes over. */
  onPaste: (text: string) => Promise<unknown>
  onPasted: () => void
}) {
  const { slug, state } = draft.recipe
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [pasting, setPasting] = useState(false)
  const [text, setText] = useState('')
  const length = pasteLength(text)

  async function discard() {
    if (!window.confirm('Discard the pending changes? The live Recipe stays as it is.')) return
    setBusy('discard')
    setError('')
    try {
      await onDiscard()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy('')
    }
  }

  async function paste(event: FormEvent) {
    event.preventDefault()
    setBusy('paste')
    setError('')
    try {
      await onPaste(text)
      setPasting(false)
      setText('')
      onPasted()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy('')
    }
  }

  return (
    <section aria-label="Pending changes" className="space-y-3 rounded-2xl bg-tip text-tip-ink p-4 text-sm">
      <p className="font-semibold">Pending changes</p>
      <p>
        Readers see the live Recipe at{' '}
        <Link to={`/${slug}`} className="underline">
          {`${BASE_PATH}/${slug}`}
        </Link>{' '}
        {state === 'unpublished'
          ? 'once it is republished; these changes stay until then.'
          : 'until you choose "Publish changes".'}
      </p>
      <div className="space-y-2">
        <button type="button" className={cardButtonClass} disabled={busy !== ''} onClick={() => void discard()}>
          {busy === 'discard' ? 'Discarding…' : 'Discard changes'}
        </button>
        {!pasting && (
          <button type="button" className={cardSecondaryButtonClass} onClick={() => setPasting(true)}>
            Paste new text
          </button>
        )}
      </div>
      {pasting && (
        <form className="space-y-2" onSubmit={(event) => void paste(event)}>
          <label className="block">
            New recipe text (starts the pending changes over; Processing runs again)
            <textarea
              className="mt-2 block w-full rounded-field border border-line-strong bg-card p-3 font-mono text-sm"
              name="recipe"
              rows={12}
              required
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          {length.hint && <p role="status">{length.hint}</p>}
          <div className="space-y-2">
            <button type="submit" className={cardButtonClass} disabled={busy !== '' || length.tooLong}>
              {busy === 'paste' ? 'Sending…' : 'Process again'}
            </button>
            <button type="button" className={cardSecondaryButtonClass} onClick={() => setPasting(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      <ErrorText error={error} />
    </section>
  )
}
