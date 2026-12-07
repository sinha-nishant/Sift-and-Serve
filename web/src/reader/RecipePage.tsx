import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { fetchRecipe, type Line, type Part, type ReaderRecipe, type Step } from './recipe'

// The Reader's recipe page at 1× Hobbyist (spec §3, §8; prototype Variant D): one column,
// photo, title and facts, Equipment, Ingredients with their Sources, then step cards.

type Loaded = { kind: 'found'; recipe: ReaderRecipe } | { kind: 'missing' } | { kind: 'failed' }
type State = { kind: 'loading' } | Loaded

export function RecipePage() {
  const { slug = '' } = useParams()
  // What was loaded, and for which slug: another slug's answer means this one is still loading.
  const [loaded, setLoaded] = useState<{ slug: string; result: Loaded }>()
  const state: State = loaded?.slug === slug ? loaded.result : { kind: 'loading' }

  useEffect(() => {
    const controller = new AbortController()
    fetchRecipe(slug, controller.signal)
      .then((result) => setLoaded({ slug, result }))
      .catch(() => {
        if (!controller.signal.aborted) setLoaded({ slug, result: { kind: 'failed' } })
      })
    return () => controller.abort()
  }, [slug])

  const title = state.kind === 'found' ? state.recipe.title : ''
  useEffect(() => {
    if (!title) return
    const before = document.title
    document.title = `${title} · Recipes`
    return () => {
      document.title = before
    }
  }, [title])

  if (state.kind === 'missing') return <RecipeNotFound />
  return (
    <div className="min-h-screen bg-flour text-cocoa antialiased">
      {state.kind === 'loading' && <p className="mx-auto max-w-2xl px-5 py-10 text-crumb">Loading…</p>}
      {state.kind === 'failed' && (
        <p role="alert" className="mx-auto max-w-2xl px-5 py-10">
          This recipe couldn’t be loaded. Please try again in a moment.
        </p>
      )}
      {state.kind === 'found' && <Recipe recipe={state.recipe} />}
    </div>
  )
}

export function RecipeNotFound() {
  return (
    <main className="min-h-screen bg-flour px-5 py-10 text-cocoa">
      <div className="mx-auto max-w-2xl">
        <h1 className="font-display text-3xl">Recipe not found</h1>
        <p className="mt-3 text-crumb">There’s no published recipe at this address.</p>
        <Link to="/" className="mt-4 inline-block font-semibold underline underline-offset-4">
          All recipes
        </Link>
      </div>
    </main>
  )
}

function Recipe({ recipe }: { recipe: ReaderRecipe }) {
  return (
    <article className="mx-auto max-w-2xl px-5 pb-24">
      {/* The photo arrives with #52; until then, its area. */}
      <div
        role="img"
        aria-label="Recipe photo"
        className="-mx-5 grid aspect-[4/3] place-items-center bg-[radial-gradient(circle_at_30%_30%,#6b4a3c,#2b1a15)] text-sm text-flour/70 sm:mx-0 sm:mt-6 sm:rounded-2xl"
      >
        {recipe.photo ? null : 'Photo coming soon'}
      </div>

      <header className="pt-6">
        <h1 className="font-display text-4xl leading-tight sm:text-5xl">{recipe.title}</h1>
        {recipe.headnote && <p className="mt-3 text-lg leading-8 text-crumb italic">{recipe.headnote}</p>}
        <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-1 text-sm">
          {recipe.makes && (
            <div>
              <dt className="inline text-crumb">Makes </dt>
              <dd className="inline font-semibold">{recipe.makes}</dd>
            </div>
          )}
          {recipe.pan && (
            <div>
              <dt className="inline text-crumb">Pan </dt>
              <dd className="inline font-semibold">{recipe.pan}</dd>
            </div>
          )}
        </dl>
        <nav className="mt-4">
          <a
            href="#method"
            className="text-sm font-semibold underline decoration-line underline-offset-4 hover:decoration-pistachio"
          >
            Jump to method
          </a>
        </nav>
      </header>

      {recipe.equipment.length > 0 && (
        <section aria-labelledby="equipment" className="mt-10">
          <h2 id="equipment" className="mb-3 font-display text-2xl">
            Equipment
          </h2>
          <ul aria-label="Equipment" className="flex flex-wrap gap-2">
            {recipe.equipment.map((name, i) => (
              <li key={i} className="rounded-full bg-white px-3 py-1 text-sm ring-1 ring-line">
                {name}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="ingredients" className="mt-10">
        <h2 id="ingredients" className="mb-4 font-display text-2xl">
          Ingredients
        </h2>
        {recipe.groups.map((group, i) => (
          <div key={i} className="mb-5">
            {group.name && <h3 className="mb-1.5 text-sm font-semibold text-pistachio">{group.name}</h3>}
            <ul className="space-y-1.5">
              {group.lines.map((line, j) => (
                <IngredientLine key={j} line={line} />
              ))}
            </ul>
          </div>
        ))}
      </section>

      {recipe.sources.length > 0 && (
        <section id="sources" aria-labelledby="sources-heading" className="mt-6 scroll-mt-4 text-sm text-crumb">
          <h2 id="sources-heading" className="font-semibold text-cocoa">
            Sources
          </h2>
          <p className="mt-1">Gram weights marked * were looked up, not weighed by the author.</p>
          <ul className="mt-2 space-y-1">
            {recipe.sources.map((s, i) => (
              <li key={i}>
                <span className="text-cocoa">{s.item}</span>:{' '}
                {s.sources.map((source, j) => (
                  <span key={j}>
                    {j > 0 && ', '}
                    {source.url ? (
                      <a href={source.url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
                        {source.name}
                      </a>
                    ) : (
                      source.name
                    )}
                  </span>
                ))}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section id="method" aria-labelledby="method-heading" className="mt-10 scroll-mt-4">
        <h2 id="method-heading" className="mb-4 font-display text-2xl">
          Method
        </h2>
        {recipe.opening_note && <p className="mb-4 leading-7">{recipe.opening_note}</p>}
        <ol className="space-y-4">
          {recipe.method.map((step) => (
            <li key={step.number}>
              <StepCard step={step} />
            </li>
          ))}
        </ol>
      </section>
    </article>
  )
}

function IngredientLine({ line }: { line: Line }) {
  return (
    <li className="grid grid-cols-[7.5rem_1fr] gap-3 sm:grid-cols-[10.5rem_1fr]">
      <span className="font-semibold tabular-nums">
        {line.amount}
        {line.looked_up && (
          <a href="#sources" aria-label="Looked up: see Sources" className="ml-0.5 text-pistachio no-underline">
            *
          </a>
        )}
      </span>
      <span>
        {line.item}
        {line.brand && <span className="text-crumb"> · {line.brand}</span>}
        {line.prep_note && <span className="text-crumb">, {line.prep_note}</span>}
        {line.optional && <span className="text-crumb"> (optional)</span>}
        {line.substitution_note && (
          <span className="mt-0.5 block text-xs text-crumb">Swap: {line.substitution_note}</span>
        )}
      </span>
    </li>
  )
}

function StepCard({ step }: { step: Step }) {
  return (
    <article
      aria-label={`Step ${step.number}`}
      className="rounded-3xl bg-white p-5 ring-1 ring-line break-inside-avoid sm:p-7"
    >
      <div className="flex items-baseline gap-3">
        <span aria-hidden="true" className="font-display text-4xl text-pistachio">
          {step.number}
        </span>
        <span className="text-sm text-crumb">{`${step.number} of ${step.of}`}</span>
      </div>
      {step.needs.length > 0 && (
        <ul aria-label="You’ll need" className="mt-3 flex flex-wrap gap-1.5">
          {step.needs.map((need, i) => (
            <li key={i} className="rounded-full bg-butter/60 px-3 py-1 text-sm">
              <span className="font-semibold">{need.amount}</span> {need.item}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-lg leading-8">
        <StepText parts={step.parts} />
      </p>
      {step.substeps.length > 0 && (
        <ol className="mt-3 space-y-2 border-l-2 border-pistachio-soft pl-4">
          {step.substeps.map((sub) => (
            <li key={sub.number} className="leading-7">
              <span className="mr-1.5 text-crumb tabular-nums">{sub.number}</span>
              <StepText parts={sub.parts} />
            </li>
          ))}
        </ol>
      )}
    </article>
  )
}

// Temperatures and times stand out; everything else reads as plain text.
function StepText({ parts }: { parts: Part[] }) {
  return parts.map((part, i) =>
    part.kind === 'temperature' || part.kind === 'duration' ? (
      <strong key={i} className="font-semibold">
        {part.text}
      </strong>
    ) : (
      <span key={i}>{part.text}</span>
    ),
  )
}
