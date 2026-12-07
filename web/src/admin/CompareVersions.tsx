import { CHIP_COLOURS } from './chipColours'
import {
  splitReferences,
  type Draft,
  type Reference,
  type Revision,
  type RevisionLevel,
} from './drafts'
import { buttonClass, ErrorText } from './ui'

type Method = Revision['method']

// Compare versions (spec §6, Phase 2): from Review, the Author has Beginner and Expert written
// in parallel, then sees them beside Hobbyist. Every Reference Beginner added (a duration or a
// size it needed for a cue) is highlighted, so the Author checks each one. The stages' own rows
// (progress, Retry Beginner / Retry Expert) sit above this, on the draft page.
export function CompareVersions({
  draft,
  writing,
  error,
  onWrite,
}: {
  draft: Draft
  writing: boolean
  error: string
  onWrite: () => void
}) {
  const copy = draft.working_copy
  if (!copy) return null
  const revisions = draft.revisions ?? {}
  const busy = [draft.beginner, draft.expert].some(
    (stage) => stage?.state === 'waiting' || stage?.state === 'running',
  )
  const started = Boolean(draft.beginner || draft.expert)
  const blocked = copy.issues.must_fix.length > 0
  const stale = Object.values(revisions).some((revision) => revision?.stale)
  const label = started ? 'Write both versions again' : 'Write Beginner and Expert versions'

  return (
    <section id="section-revisions" aria-label="Compare versions" className="space-y-4 rounded border border-stone-200 p-4">
      <h2 className="font-semibold">Compare versions</h2>
      {!started && (
        <p className="text-sm text-stone-600">
          When your steps look right, the AI writes a Beginner version (more explanation, cues
          and warnings) and an Expert one (short and direct) from them, at the same time.
        </p>
      )}
      {stale && (
        <p className="text-sm text-stone-700">
          You changed your steps after these versions were written.
        </p>
      )}
      {!busy && (
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            className={buttonClass}
            disabled={writing || blocked}
            onClick={onWrite}
          >
            {writing ? 'Starting…' : label}
          </button>
          {blocked && (
            <span className="text-sm text-stone-600">Fix the items marked “Must fix” first.</span>
          )}
        </div>
      )}
      <ErrorText error={error} />
      {(revisions.beginner || revisions.expert) && (
        <div className="grid gap-4 lg:grid-cols-3">
          <Column level="beginner" title="Beginner" revision={revisions.beginner} references={copy.references} />
          <div className="rounded border border-stone-200 p-3">
            <h3 className="mb-2 font-semibold">Hobbyist (yours)</h3>
            <Steps method={copy.method} references={copy.references} newReferences={[]} />
          </div>
          <Column level="expert" title="Expert" revision={revisions.expert} references={copy.references} />
        </div>
      )}
    </section>
  )
}

function Column({
  level,
  title,
  revision,
  references,
}: {
  level: RevisionLevel
  title: string
  revision: Revision | undefined
  references: Record<string, Reference>
}) {
  return (
    <div className="rounded border border-stone-200 p-3" data-testid={`version-${level}`}>
      <h3 className="mb-2 font-semibold">{title}</h3>
      {!revision ? (
        <p className="text-sm text-stone-600">Not written yet.</p>
      ) : (
        <>
          {revision.checks.length > 0 && (
            <ul className="mb-2 list-disc pl-5 text-sm text-red-800">
              {revision.checks.map((check) => (
                <li key={check}>{check}</li>
              ))}
            </ul>
          )}
          {revision.new_references.length > 0 && (
            <p className="mb-2 text-sm text-stone-700">
              <NewMark /> marks a time or size {title} added. Check each one.
            </p>
          )}
          <Steps
            method={revision.method}
            references={{ ...references, ...revision.references }}
            newReferences={revision.new_references}
          />
          {revision.sources.length > 0 && (
            <p className="mt-3 text-sm text-stone-600">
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
      )}
    </div>
  )
}

function Steps({
  method,
  references,
  newReferences,
}: {
  method: Method
  references: Record<string, Reference>
  newReferences: string[]
}) {
  return (
    <ol className="space-y-2 text-sm">
      {method.map((step) => (
        <li key={step.number} className="grid grid-cols-[1.25rem_1fr] gap-1">
          <span className="text-stone-500">{step.number}</span>
          <div>
            <Text text={step.text} references={references} newReferences={newReferences} />
            {step.substeps.length > 0 && (
              <ol className="mt-1 space-y-1 border-l-2 border-stone-200 pl-2">
                {step.substeps.map((sub, n) => (
                  <li key={n}>
                    <span className="mr-1 text-stone-500">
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
  references: Record<string, Reference>
  newReferences: string[]
}) {
  return (
    <>
      {splitReferences(text, references).map((piece, n) => {
        if (typeof piece === 'string') return piece
        const added = newReferences.includes(piece.ref)
        const colour = CHIP_COLOURS[piece.reference.kind] ?? 'bg-stone-200'
        return (
          <span
            key={n}
            className={`rounded px-1 ${colour} ${added ? 'font-semibold ring-2 ring-amber-500' : ''}`}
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
    <span aria-label="new" className="mr-0.5 text-amber-700">
      ✦
    </span>
  )
}
