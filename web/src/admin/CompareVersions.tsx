import { panelClass } from '../surfaces'
import { useState } from 'react'
import { CHIP_COLOURS } from './chipColours'
import {
  splitReferences,
  type Draft,
  type ReferenceLabel,
  type Revision,
  type RevisionLevel,
  type RevisionNote,
} from './drafts'
import { cardButtonClass, cardSecondaryButtonClass, secondaryButtonClass } from '../buttons'
import { ErrorText } from './ui'
import { inputClass } from '../surfaces'

type Method = Revision['method']

// Compare versions (spec §6, Phase 2): from Review, the Author has Beginner and Expert written
// in parallel, then sees them beside Hobbyist. Every Reference Beginner added (a duration or a
// size it needed for a cue) is highlighted, so the Author checks each one. The stages' own rows
// (progress, Retry Beginner / Retry Expert) sit above this, on the draft page.
//
// The Author never types a Revision's text: "Rewrite" asks that level's model again, with an
// optional instruction that is saved as a Revision note for the level. Its notes are listed under
// it, to edit or remove, and every later rewrite of the level sends them all.
export function CompareVersions({
  draft,
  writing,
  error,
  onWrite,
  onRewrite,
  onChangeNote,
}: {
  draft: Draft
  writing: boolean
  error: string
  onWrite: () => void
  onRewrite: (level: RevisionLevel, instruction: string) => Promise<void>
  // Edit a note (text) or remove it (null).
  onChangeNote: (noteId: number, text: string | null) => Promise<void>
}) {
  const copy = draft.working_copy
  if (!copy) return null
  const revisions = draft.revisions ?? {}
  const busy = isBusy(draft.beginner) || isBusy(draft.expert)
  const started = Boolean(draft.beginner || draft.expert)
  const blocked = copy.issues.must_fix.length > 0
  const stale = Object.values(revisions).some((revision) => revision?.stale)
  const label = started ? 'Write both versions again' : 'Write Beginner and Expert versions'

  return (
    <section id="section-revisions" aria-label="Compare versions" className={`space-y-4 ${panelClass}`}>
      <h2 className="font-semibold">Compare versions</h2>
      {!started && (
        <p className="text-sm text-muted">
          When your steps look right, the AI writes a Beginner version (more explanation, cues
          and warnings) and an Expert one (short and direct) from them, at the same time.
        </p>
      )}
      {stale && (
        <p className="text-sm text-ink">
          You changed your steps after these versions were written.
        </p>
      )}
      {!busy && (
        <div className="space-y-2">
          <button
            type="button"
            className={cardButtonClass}
            disabled={writing || blocked}
            onClick={onWrite}
          >
            {writing ? 'Starting…' : label}
          </button>
          {blocked && (
            <p className="text-center text-sm text-muted">Fix the items marked “Must fix” first.</p>
          )}
        </div>
      )}
      <ErrorText error={error} />
      {(revisions.beginner || revisions.expert) && (
        <div className="grid gap-4 lg:grid-cols-3">
          <Column
            level="beginner"
            title="Beginner"
            revision={revisions.beginner}
            references={copy.references}
            notes={draft.revision_notes?.beginner ?? []}
            busy={isBusy(draft.beginner)}
            blocked={blocked}
            onRewrite={onRewrite}
            onChangeNote={onChangeNote}
          />
          <div className="rounded-2xl border border-line bg-card p-4">
            <h3 className="mb-2 font-semibold">Hobbyist (yours)</h3>
            <Steps method={copy.method} references={copy.references} newReferences={[]} />
          </div>
          <Column
            level="expert"
            title="Expert"
            revision={revisions.expert}
            references={copy.references}
            notes={draft.revision_notes?.expert ?? []}
            busy={isBusy(draft.expert)}
            blocked={blocked}
            onRewrite={onRewrite}
            onChangeNote={onChangeNote}
          />
        </div>
      )}
    </section>
  )
}

function isBusy(stage: Draft['beginner']): boolean {
  return stage?.state === 'waiting' || stage?.state === 'running'
}

function Column({
  level,
  title,
  revision,
  references,
  notes,
  busy,
  blocked,
  onRewrite,
  onChangeNote,
}: {
  level: RevisionLevel
  title: string
  revision: Revision | undefined
  references: Record<string, ReferenceLabel>
  notes: RevisionNote[]
  busy: boolean
  blocked: boolean
  onRewrite: (level: RevisionLevel, instruction: string) => Promise<void>
  onChangeNote: (noteId: number, text: string | null) => Promise<void>
}) {
  return (
    <div className="rounded-2xl border border-line bg-card p-4" data-testid={`version-${level}`}>
      <h3 className="mb-2 font-semibold">{title}</h3>
      <RevisionSteps title={title} revision={revision} references={references} />
      <Notes title={title} notes={notes} onChange={onChangeNote} />
      {revision && !busy && (
        <RewriteForm level={level} title={title} blocked={blocked} onRewrite={onRewrite} />
      )}
      {busy && <p className="mt-3 text-sm text-muted">Writing the {title} version…</p>}
    </div>
  )
}

// One written Revision, read-only: its failing checks, its Steps with every Reference as words
// (its own new ones marked) and its sources. The demo shows its levels with this too.
export function RevisionSteps({
  title,
  revision,
  references,
}: {
  title: string
  revision: Revision | undefined
  references: Record<string, ReferenceLabel>
}) {
  if (!revision) return <p className="text-sm text-muted">Not written yet.</p>
  return (
    <>
      {revision.checks.length > 0 && (
        <ul className="mb-2 list-disc pl-5 text-sm text-warn">
          {revision.checks.map((check) => (
            <li key={check}>{check}</li>
          ))}
        </ul>
      )}
      {revision.new_references.length > 0 && (
        <p className="mb-2 text-sm text-ink">
          <NewMark /> marks a time or size {title} added. Check each one.
        </p>
      )}
      <Steps
        method={revision.method}
        references={{ ...references, ...revision.references }}
        newReferences={revision.new_references}
      />
      {revision.sources.length > 0 && (
        <p className="mt-3 text-sm text-muted">
          Sources:{' '}
          {revision.sources.map((source, n) => (
            <span key={source.url}>
              {n > 0 && ' · '}
              <a className="underline" href={source.url} target="_blank" rel="noopener noreferrer">
                {source.title || source.url}
              </a>
            </span>
          ))}
        </p>
      )}
    </>
  )
}

const MAX_NOTE = 1000

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

// The level's Revision notes, each editable and removable.
function Notes({
  title,
  notes,
  onChange,
}: {
  title: string
  notes: RevisionNote[]
  onChange: (noteId: number, text: string | null) => Promise<void>
}) {
  if (notes.length === 0) return null
  return (
    <section aria-label={`${title} notes`} className="mt-3 border-t border-line pt-3">
      <h4 className="text-sm font-semibold">Your notes for {title}</h4>
      <p className="text-xs text-muted">Every rewrite of {title} follows these.</p>
      <ul className="mt-2 space-y-2">
        {notes.map((note) => (
          <NoteItem key={note.id} note={note} onChange={onChange} />
        ))}
      </ul>
    </section>
  )
}

function NoteItem({
  note,
  onChange,
}: {
  note: RevisionNote
  onChange: (noteId: number, text: string | null) => Promise<void>
}) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(note.text)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  async function change(next: string | null) {
    setSaving(true)
    setError('')
    try {
      await onChange(note.id, next)
      setEditing(false)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <li className="text-sm">
      {editing ? (
        <div className="space-y-2">
          <label className="block">
            <span className="sr-only">Note</span>
            <textarea
              className={inputClass}
              rows={2}
              maxLength={MAX_NOTE}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </label>
          <div className="space-y-2">
            <button
              type="button"
              className={cardButtonClass}
              disabled={saving || !text.trim()}
              onClick={() => void change(text)}
            >
              {saving ? 'Saving…' : 'Save note'}
            </button>
            <button
              type="button"
              className={cardSecondaryButtonClass}
              onClick={() => {
                setText(note.text)
                setEditing(false)
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="flex items-start justify-between gap-2">
          <span>{note.text}</span>
          <span className="flex shrink-0 gap-2">
            <button
              type="button"
              className={secondaryButtonClass}
              onClick={() => {
                setText(note.text)
                setEditing(true)
              }}
            >
              Edit
            </button>
            <button
              type="button"
              className={secondaryButtonClass}
              disabled={saving}
              onClick={() => void change(null)}
            >
              Remove
            </button>
          </span>
        </div>
      )}
      <ErrorText error={error} />
    </li>
  )
}

// "Rewrite Beginner" / "Rewrite Expert", with an optional instruction saved as a note.
function RewriteForm({
  level,
  title,
  blocked,
  onRewrite,
}: {
  level: RevisionLevel
  title: string
  blocked: boolean
  onRewrite: (level: RevisionLevel, instruction: string) => Promise<void>
}) {
  const [instruction, setInstruction] = useState('')
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState('')

  async function rewrite() {
    setStarting(true)
    setError('')
    try {
      await onRewrite(level, instruction)
      // Stays "Starting…" until the check shows the level being written, which replaces this
      // form, so a second click can't ask again.
      setInstruction('')
    } catch (err) {
      setError(errorText(err))
      setStarting(false)
    }
  }

  return (
    <div className="mt-3 space-y-2 border-t border-line pt-3">
      <label className="block text-sm">
        Instruction for the {title} rewrite (optional)
        <textarea
          className={inputClass}
          rows={2}
          maxLength={MAX_NOTE}
          placeholder="Don't tell them to sift the flour."
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
        />
      </label>
      <p className="text-xs text-muted">
        Saved as a note: every later rewrite of {title} follows it.
      </p>
      <button
        type="button"
        className={cardButtonClass}
        disabled={starting || blocked}
        onClick={() => void rewrite()}
      >
        {starting ? 'Starting…' : `Rewrite ${title}`}
      </button>
      {blocked && (
        <p className="text-sm text-muted">Fix the items marked “Must fix” first.</p>
      )}
      <ErrorText error={error} />
    </div>
  )
}

function Steps({
  method,
  references,
  newReferences,
}: {
  method: Method
  references: Record<string, ReferenceLabel>
  newReferences: string[]
}) {
  return (
    <ol className="space-y-2 text-sm">
      {method.map((step) => (
        <li key={step.number} className="grid grid-cols-[1.25rem_1fr] gap-1">
          <span className="text-muted">{step.number}</span>
          <div>
            <Text text={step.text} references={references} newReferences={newReferences} />
            {step.substeps.length > 0 && (
              <ol className="mt-1 space-y-1 border-l-2 border-line pl-2">
                {step.substeps.map((sub, n) => (
                  <li key={n}>
                    <span className="mr-1 text-muted">
                      {step.number}.{n + 1}
                    </span>
                    <Text text={sub} references={references} newReferences={newReferences} />
                  </li>
                ))}
              </ol>
            )}
          </div>
        </li>
      ))}
    </ol>
  )
}

function Text({
  text,
  references,
  newReferences,
}: {
  text: string
  references: Record<string, ReferenceLabel>
  newReferences: string[]
}) {
  return (
    <>
      {splitReferences(text, references).map((piece, n) => {
        if (typeof piece === 'string') return piece
        const added = newReferences.includes(piece.ref)
        const colour = CHIP_COLOURS[piece.reference.kind] ?? 'bg-line-strong'
        return (
          <span
            key={n}
            className={`rounded px-1 ${colour} ${added ? 'font-semibold ring-2 ring-tm' : ''}`}
            title={`${piece.ref}: ${piece.reference.kind.replace('_', ' ')}${added ? ', added by Beginner' : ''}`}
            data-new-reference={added ? piece.ref : undefined}
          >
            {added && <NewMark />}
            {piece.reference.label}
          </span>
        )
      })}
    </>
  )
}

function NewMark() {
  return (
    <span aria-label="new" className="mr-0.5 text-tip-ink">
      ✦
    </span>
  )
}
