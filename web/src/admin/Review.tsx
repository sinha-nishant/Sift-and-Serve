import { panelClass } from '../surfaces'
import { Fragment, lazy, Suspense, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { BASE_PATH } from '../basePath'
import {
  EditRefused,
  splitReferences,
  type Draft,
  type Edit,
  type EquipmentItem,
  type Issue,
  type IssueAction,
  type Issues as IssueList,
  type IssueTarget,
  type Line,
  type Lists,
  type LookedUp,
  type Measure,
  type PublishChangesStatus,
  type Reference,
  type RevisionLevel,
  type WorkingCopy,
} from './drafts'
import { CHIP_COLOURS } from './chipColours'
import { pickerItems } from './refDoc'
import { buttonClass, cardButtonClass, cardSecondaryButtonClass, iconButtonClass, secondaryButtonClass } from '../buttons'
import { ErrorText } from './ui'
import { inputClass } from '../surfaces'

// Review (spec §6 "Review: what the Author can edit"): the processed draft, editable. Every
// save is one small edit; FastAPI applies it, reruns the parse checks and answers with the
// saved draft. The Author never types Beginner or Expert text.

// What Review needs of a draft: the Admin area passes its whole draft, the demo its run's.
// The demo's recipe (Schemas['DemoRecipe']) has no Publish history; Review needs none.
export type ReviewDraft = Pick<Draft, 'working_copy' | 'lists'> & {
  recipe: Omit<Draft['recipe'], 'first_published_at' | 'pending_changes'>
}

export type Save = (edit: Edit) => Promise<ReviewDraft>

const PAN_TYPES = ['shaped_pan', 'counted', 'pot']

function kindName(kind: string) {
  return kind.replace('_', ' ')
}

// Runs a save and keeps what FastAPI said if it refused.
function useSaving(save: Save) {
  const [error, setError] = useState('')
  const [suggestion, setSuggestion] = useState<string>()
  const [busy, setBusy] = useState(false)
  // The saved draft, or undefined if the save was refused.
  async function run(edit: Edit): Promise<ReviewDraft | undefined> {
    setBusy(true)
    setError('')
    setSuggestion(undefined)
    try {
      return await save(edit)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      if (err instanceof EditRefused) setSuggestion(err.suggestion)
      return undefined
    } finally {
      setBusy(false)
    }
  }
  return { run, error, suggestion, busy }
}

export function ReviewView({
  draft,
  save,
  stale,
  onReload,
}: {
  draft: ReviewDraft
  save: Save
  stale: boolean
  onReload: () => void
}) {
  // The "New item for the list…" form: closed (null), or open with a name to start from. Each
  // opening is numbered, so "Add to list" brings the form back into view even when it is open.
  const [newItem, setNewItem] = useState<NewItem | null>(null)
  const openNewItem = (name: string) => setNewItem((was) => ({ name, n: (was?.n ?? 0) + 1 }))
  const copy = draft.working_copy
  const lists = draft.lists
  if (!copy || !lists) return null
  return (
    <article className="space-y-8">
      {stale && (
        <div
          role="status"
          className="flex items-center justify-between gap-3 rounded-2xl bg-tip text-tip-ink p-3 text-sm"
        >
          <span>Changed on another device — reload</span>
          <button type="button" className={secondaryButtonClass} onClick={onReload}>
            Reload
          </button>
        </div>
      )}
      <header>
        <h2 className="text-xl font-semibold">{copy.title}</h2>
        <p className="text-sm text-muted">
          {copy.category.name || 'No category yet'}
          {copy.category.is_new && ' (new Category, proposed)'}
          {' · '}
          {copy.yield ? `Makes ${copy.yield}` : 'Yield missing'}
          {copy.times.total.text && ` · Total time ${copy.times.total.text}`}
          {copy.times.active.text && ` (${copy.times.active.text} active)`}
        </p>
      </header>
      <IssuesPanel issues={copy.issues} save={save} onAddToList={openNewItem} />
      <Basics draft={draft} copy={copy} lists={lists} save={save} />
      <EquipmentEditor
        copy={copy}
        lists={lists}
        save={save}
        newItem={newItem}
        openNewItem={openNewItem}
        closeNewItem={() => setNewItem(null)}
      />
      <IngredientsEditor copy={copy} save={save} />
      <StepsEditor copy={copy} save={save} />
    </article>
  )
}

function Section({ title, id, children }: { title: string; id?: string; children: ReactNode }) {
  return (
    <section aria-label={title} id={id} tabIndex={id ? -1 : undefined} className="space-y-3 outline-offset-4">
      <h3 className="font-semibold">{title}</h3>
      {children}
    </section>
  )
}

// The pencil on an "Edit" icon button (Claude Design's).
function PencilIcon() {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
    </svg>
  )
}

// ---------- Issues panel ----------

// The elements an Issues panel item can take the Author to, most specific first: the control
// that fixes it, else the row or section it concerns.
function targetIds(target: IssueTarget): string[] {
  switch (target.field) {
    case 'yield':
      return ['field-yield', 'edit-basics']
    case 'total_time':
      return ['field-total-time', 'edit-basics']
    case 'active_time':
      return ['field-active-time', 'edit-basics']
    case 'category':
      return ['field-category', 'edit-basics']
    case 'base_pan':
      return ['field-base-pan']
    case 'equipment':
      return target.id
        ? [`equipment-${target.id}-size`, `equipment-${target.id}`, 'section-equipment']
        : ['section-equipment']
    case 'line':
      return [`line-${target.id}`, 'section-ingredients']
    case 'step':
      return [`step-${target.number}`, 'section-steps']
    default:
      return [`section-${target.field}`]
  }
}

function goTo(target: IssueTarget, open = true) {
  const element = targetIds(target)
    .map((id) => document.getElementById(id))
    .find((e) => e !== null)
  if (!element) return
  // A section in view mode: open its form, then go to the field once it is there.
  if (open && element.dataset.opens !== undefined) {
    element.click()
    setTimeout(() => goTo(target, false))
    return
  }
  element.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  element.focus({ preventScroll: true })
}

const TIERS: { key: keyof IssueList; title: string; about: string; colour: string }[] = [
  { key: 'must_fix', title: 'Must fix', about: 'These block Publish.', colour: 'text-warn' },
  { key: 'check', title: 'Check', about: 'Confirm each of these is right.', colour: 'text-tip-ink' },
  { key: 'fyi', title: 'FYI', about: 'For your information.', colour: 'text-muted' },
]

function IssuesPanel({
  issues,
  save,
  onAddToList,
}: {
  issues: IssueList
  save: Save
  onAddToList: (name: string) => void
}) {
  const { run, error, busy } = useSaving(save)
  const empty = TIERS.every(({ key }) => issues[key].length === 0)

  function act(action: IssueAction, item: Issue) {
    if (action === 'accept') {
      // An unused line's suggestion goes into its Step; an estimate (its field in `name`) or
      // the conversions item is confirmed.
      if (item.target.field === 'line') void run({ op: 'use_line', id: item.target.id })
      else if (ESTIMATE_FIELDS.includes(item.name)) void run({ op: 'accept_estimate', field: item.name })
      else void run({ op: 'accept_conversions' })
    } else if (action === 'remove_line') void run({ op: 'remove_line', id: item.target.id })
    else if (action === 'edit_steps') goTo({ field: 'steps' })
    else if (action === 'edit_ingredients') goTo({ field: 'ingredients' })
    else onAddToList(item.name)
  }

  return (
    <section id="section-issues" tabIndex={-1} aria-label="Issues" className={`space-y-3 ${panelClass} text-sm`}>
      <h3 className="font-semibold">Issues</h3>
      {empty && <p className="text-muted">Nothing to fix or check.</p>}
      {TIERS.filter(({ key }) => issues[key].length > 0).map(({ key, title, about, colour }) => (
        <div key={key} className="space-y-1">
          <h4 className={`font-semibold ${colour}`}>{title}</h4>
          <p className="text-xs text-muted">{about}</p>
          <ul className="space-y-2">
            {issues[key].map((item, n) => (
              <li key={n} className="space-y-1">
                {/* The item itself goes to where it is fixed: a row, not an underlined link. */}
                <button
                  type="button"
                  className="-mx-2 block w-[calc(100%+1rem)] rounded px-2 py-1 text-left hover:bg-seg focus-visible:bg-seg"
                  onClick={() => goTo(item.target)}
                >
                  {item.text}
                  <span aria-hidden="true" className="ml-1 text-faint">
                    →
                  </span>
                </button>
                {item.actions.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {item.actions.map((action) => (
                      <button
                        key={action}
                        type="button"
                        className={secondaryButtonClass}
                        disabled={busy}
                        onClick={() => act(action, item)}
                      >
                        {ACTION_LABELS[action]}
                      </button>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <ErrorText error={error} />
    </section>
  )
}

// Values Processing estimated: their Check item's `name` is the field.
const ESTIMATE_FIELDS = ['yield', 'total_time', 'active_time', 'pan_size']

const ACTION_LABELS: Record<IssueAction, string> = {
  accept: 'Accept',
  remove_line: 'Remove from list',
  edit_steps: 'Edit steps',
  edit_ingredients: 'Edit',
  add_to_list: 'Add to list',
}

// Publish (spec §6): disabled while any Must fix remains, saying which. The Photo & publish
// step passes `onPublish` once publishing exists.
// The server checks again at Publish (Must fix items, and both Revisions written, current and
// passing their checks); what it refuses for is listed under the button.
//
// Check items don't block Publish, but with any still open the button first warns, naming them,
// with "Review them" (to the Issues panel) and "Publish anyway".
//
// For a published Recipe's pending changes the button says "Publish changes" (spec §7): stale
// Revisions are rewritten first, so `status` says while that runs (the button waits), or that
// nothing went live because a rewrite still fails, and why.
//
// `waitFor` holds Publish back while the photo is being cropped or uploaded, saying so.
export function PublishStep({
  mustFix,
  check = [],
  onPublish,
  publishing = false,
  waitFor = '',
  refusal,
  action = 'Publish',
  status,
}: {
  mustFix: Issue[]
  check?: Issue[]
  onPublish: () => void
  publishing?: boolean
  waitFor?: string
  refusal?: { message: string; reasons: string[] }
  action?: string
  status?: PublishChangesStatus | null
}) {
  const blocked = mustFix.length > 0
  const rewriting = status?.state === 'rewriting'
  const count = `${mustFix.length} Must fix ${mustFix.length === 1 ? 'item' : 'items'}`
  const [warning, setWarning] = useState(false)
  const warn = warning && check.length > 0
  // A refusal is the one thing to say about Publish then: never beside "Nothing blocks Publish."
  const refused = refusal !== undefined && !blocked && waitFor === ''
  return (
    <section aria-label={action} className={`space-y-2 ${panelClass} text-sm`}>
      {!refused && (
        <p id="publish-why" className={`text-center ${blocked ? 'text-warn' : 'text-muted'}`}>
          {blocked
            ? `Fix ${count} before publishing: ${mustFix.map((x) => x.text).join('; ')}.`
            : waitFor || 'Nothing blocks Publish.'}
        </p>
      )}
      <button
        type="button"
        className={cardButtonClass}
        disabled={blocked || publishing || rewriting || waitFor !== ''}
        aria-describedby="publish-why"
        onClick={() => (check.length > 0 ? setWarning(true) : onPublish())}
      >
        {publishing || rewriting ? 'Publishing…' : action}
      </button>
      {warn && !blocked && (
        <div role="alert" className="space-y-2 rounded-xl border border-line bg-tip p-4 text-tip-ink">
          <p className="font-semibold">
            {check.length === 1 ? '1 Check item is' : `${check.length} Check items are`} not checked yet:
          </p>
          <ul className="list-disc pl-5">
            {check.map((item) => (
              <li key={item.text}>{item.text}</li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={cardButtonClass}
              onClick={() => {
                setWarning(false)
                goTo({ field: 'issues' })
              }}
            >
              Review them
            </button>
            <button
              type="button"
              className={cardSecondaryButtonClass}
              disabled={waitFor !== ''}
              onClick={() => {
                setWarning(false)
                onPublish()
              }}
            >
              {`${action} anyway`}
            </button>
          </div>
        </div>
      )}
      {rewriting && (
        <p role="status" className="text-muted">
          {`Rewriting the ${status.levels.map(levelName).join(' and ')} ${status.levels.length === 1 ? 'Revision' : 'Revisions'} first; the changes go live when ${status.levels.length === 1 ? 'it passes its' : 'they pass their'} checks.`}
        </p>
      )}
      {status?.state === 'needs_attention' && (
        <div role="alert" className="text-warn">
          <p className="font-semibold">Needs attention: nothing went live.</p>
          {status.reasons.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {status.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {refusal && (
        <div role="alert" id={refused ? 'publish-why' : undefined} className="text-warn">
          <p>{refusal.message}</p>
          {refusal.reasons.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {refusal.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}

// After Publish: the Recipe is live at `/recipes/<slug>`, and its slug is locked. "Edit" starts
// pending changes from the live Recipe (spec §7); Readers keep the live one meanwhile.
export function PublishedStep({
  slug,
  onEdit,
  editing = false,
}: {
  slug: string
  onEdit?: () => void
  editing?: boolean
}) {
  return (
    <section aria-label="Published" className={`space-y-2 ${panelClass} text-sm`}>
      <p className="font-semibold">Published.</p>
      <p>
        Readers can open it at{' '}
        <Link to={`/${slug}`} className="underline">
          {`${BASE_PATH}/${slug}`}
        </Link>
        .
      </p>
      {onEdit && (
        <button type="button" className={cardButtonClass} disabled={editing} onClick={onEdit}>
          {editing ? 'Opening…' : 'Edit'}
        </button>
      )}
    </section>
  )
}

function levelName(level: RevisionLevel): string {
  return level === 'beginner' ? 'Beginner' : 'Expert'
}

// ---------- Basics ----------

const YIELD_KINDS: [string, string][] = [
  ['pieces', 'pieces'],
  ['servings', 'servings'],
  ['amount', 'an amount'],
  ['whole_items', 'whole items'],
]
const NEW_CATEGORY = '__new'

// The Category select's value for a saved draft: a listed id, the proposed one, or none.
function categoryChoice(copy: WorkingCopy, lists: Lists): string {
  const listed = lists.categories.find((c) => !copy.category.is_new && c.name === copy.category.name)
  return listed ? `id:${listed.id}` : copy.category.is_new ? 'proposed' : ''
}

// The yield unit's plural ("roll" → "rolls", "pastry" → "pastries"). A word ending in s is
// taken as already plural or uncountable ("servings", "glass").
function pluralOf(word: string): string {
  const w = word.trim()
  if (!w || /s$/i.test(w)) return w
  if (/[^aeiou]y$/i.test(w)) return `${w.slice(0, -1)}ies`
  if (/(x|z|ch|sh)$/i.test(w)) return `${w}es`
  return `${w}s`
}

type BasicsProps = { draft: ReviewDraft; copy: WorkingCopy; lists: Lists; save: Save }

function numberText(value: number | null): string {
  return value === null ? '' : String(value)
}

// Like an Ingredient line or a Step, the basics show as they are until the Author asks to edit.
function Basics(props: BasicsProps) {
  const [editing, setEditing] = useState(false)
  const { draft, copy } = props
  const kind = YIELD_KINDS.find(([value]) => value === copy.yield_value?.kind)?.[1]
  const category = copy.category.name
    ? `${copy.category.name}${copy.category.is_new ? ' (new, joins the list at Publish)' : ''}`
    : null
  const rows: [string, ReactNode][] = [
    ['Title', copy.title],
    ['Makes', copy.yield ? `${copy.yield}${kind ? ` (counts ${kind})` : ''}` : <em>Missing</em>],
    ['Total time', copy.times.total.text || <em>Missing</em>],
    ['Active time', copy.times.active.text || <em>Missing</em>],
    ['Headnote', copy.headnote || <span className="text-muted">None</span>],
    ['Category', category ?? <span className="text-muted">No category yet</span>],
    ...(draft.recipe.slug_editable ? [['Slug', draft.recipe.slug] as [string, ReactNode]] : []),
  ]
  return (
    <Section title="Basics" id="section-basics">
      {editing ? (
        <BasicsForm {...props} onDone={() => setEditing(false)} />
      ) : (
        <div className="flex items-start justify-between gap-3">
          <dl className="grid grid-cols-[6rem_1fr] gap-x-3 gap-y-1 text-sm">
            {rows.map(([label, value]) => (
              <Fragment key={label}>
                <dt className="text-muted">{label}</dt>
                <dd className="whitespace-pre-line">{value}</dd>
              </Fragment>
            ))}
          </dl>
          <button
            type="button"
            id="edit-basics"
            data-opens=""
            className={iconButtonClass}
            aria-label="Edit basics"
            title="Edit basics"
            onClick={() => setEditing(true)}
          >
            <PencilIcon />
          </button>
        </div>
      )}
    </Section>
  )
}

function BasicsForm({ draft, copy, lists, save, onDone }: BasicsProps & { onDone: () => void }) {
  const [title, setTitle] = useState(copy.title)
  const [headnote, setHeadnote] = useState(copy.headnote)
  const [quantity, setQuantity] = useState(copy.yield_value ? String(copy.yield_value.quantity) : '')
  const [unit, setUnit] = useState(copy.yield_value?.unit ?? '')
  const [kind, setKind] = useState(copy.yield_value?.kind ?? 'pieces')
  const [total, setTotal] = useState(numberText(copy.times.total.minutes))
  const [active, setActive] = useState(numberText(copy.times.active.minutes))
  const [category, setCategory] = useState(categoryChoice(copy, lists))
  const [newCategory, setNewCategory] = useState('')
  const [slug, setSlug] = useState(draft.recipe.slug)
  const { run, error, suggestion, busy } = useSaving(save)

  function categoryEdit() {
    if (category.startsWith('id:')) return { id: Number(category.slice(3)) }
    if (category === 'proposed') return { new: copy.category.name }
    if (category === NEW_CATEGORY) return { new: newCategory }
    return null
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    // An unchanged unit keeps its saved plural; a new one gets the usual English plural.
    const plural = unit === copy.yield_value?.unit ? copy.yield_value.unit_plural : pluralOf(unit)
    const saved = await run({
      op: 'basics',
      title,
      headnote,
      yield: quantity.trim()
        ? { quantity: Number(quantity), unit, unit_plural: plural || unit, kind }
        : null,
      // Blank clears a time (a Must fix until it is filled in again).
      total_minutes: total.trim() ? Number(total) : null,
      active_minutes: active.trim() ? Number(active) : null,
      category: categoryEdit(),
      ...(draft.recipe.slug_editable ? { slug } : {}),
    })
    if (saved) onDone()
  }

  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={submit}>
      <label className="block sm:col-span-2">
        Title
        <input className={inputClass} value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <fieldset className="grid grid-cols-[6rem_1fr] gap-2 sm:col-span-2">
        <legend>Makes</legend>
        <label className="block text-sm">
          How many
          <input
            id="field-yield"
            className={inputClass}
            type="number"
            min="0"
            step="any"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
          />
        </label>
        <label className="block text-sm">
          Unit, one
          <input className={inputClass} value={unit} onChange={(e) => setUnit(e.target.value)} />
        </label>
        <label className="col-span-2 block text-sm">
          It counts
          <select className={inputClass} value={kind} onChange={(e) => setKind(e.target.value)}>
            {YIELD_KINDS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </fieldset>
      <fieldset className="grid grid-cols-2 gap-2 sm:col-span-2">
        <legend>Times, in minutes (bake and cook times stay in the steps)</legend>
        <label className="block text-sm">
          Total time
          <input
            id="field-total-time"
            className={inputClass}
            type="number"
            min="1"
            step="any"
            value={total}
            onChange={(e) => setTotal(e.target.value)}
          />
        </label>
        <label className="block text-sm">
          Active time
          <input
            id="field-active-time"
            className={inputClass}
            type="number"
            min="1"
            step="any"
            value={active}
            onChange={(e) => setActive(e.target.value)}
          />
        </label>
        <p className="col-span-2 text-xs text-muted">
          Total time runs from start to finish, including proofing, chilling and resting. Active
          time leaves those out.
        </p>
      </fieldset>
      <label className="block sm:col-span-2">
        Headnote (optional, hidden at Expert)
        <textarea
          className={inputClass}
          rows={3}
          value={headnote}
          onChange={(e) => setHeadnote(e.target.value)}
        />
      </label>
      <label className="block">
        Category
        <select
          id="field-category"
          className={inputClass}
          value={category}
          onChange={(e) => setCategory(e.target.value)}
        >
          <option value="">No category yet</option>
          {copy.category.is_new && (
            <option value="proposed">{`${copy.category.name} (new, joins the list at Publish)`}</option>
          )}
          {lists.categories.map((c) => (
            <option key={c.id} value={`id:${c.id}`}>
              {c.name}
            </option>
          ))}
          <option value={NEW_CATEGORY}>New category…</option>
        </select>
      </label>
      {category === NEW_CATEGORY && (
        <label className="block">
          New category name
          <input
            className={inputClass}
            value={newCategory}
            onChange={(e) => setNewCategory(e.target.value)}
          />
        </label>
      )}
      {draft.recipe.slug_editable && (
        <label className="block sm:col-span-2">
          Slug (permanent once published)
          <input className={inputClass} value={slug} onChange={(e) => setSlug(e.target.value)} />
        </label>
      )}
      <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
        <button className={buttonClass} type="submit" disabled={busy}>
          Save basics
        </button>
        <button type="button" className={secondaryButtonClass} onClick={onDone}>
          Cancel
        </button>
        <ErrorText error={error} />
        {suggestion && (
          <button type="button" className={secondaryButtonClass} onClick={() => setSlug(suggestion)}>
            {`Use ${suggestion}`}
          </button>
        )}
      </div>
    </form>
  )
}

// ---------- Equipment ----------

const NEW_ITEM = '__new'
type NewItem = { name: string; n: number }

function EquipmentEditor({
  copy,
  lists,
  save,
  newItem,
  openNewItem,
  closeNewItem,
}: {
  copy: WorkingCopy
  lists: Lists
  save: Save
  newItem: NewItem | null
  openNewItem: (name: string) => void
  closeNewItem: () => void
}) {
  const { run, error, busy } = useSaving(save)
  const onRecipe = new Set(copy.equipment.map((e) => e.name.toLowerCase()))
  const rest = lists.equipment.filter((e) => !onRecipe.has(e.name.toLowerCase()))
  const pans = copy.equipment.filter((e) => PAN_TYPES.includes(e.type))
  const base = copy.equipment.find((e) => e.is_base_pan)

  return (
    <Section title="Equipment" id="section-equipment">
      <ul className="flex flex-wrap gap-2">
        {copy.equipment.map((e) => (
          <EquipmentChip
            key={e.id}
            item={e}
            sizes={lists.equipment.find((x) => x.name === e.name)?.sizes ?? []}
            run={run}
            busy={busy}
          />
        ))}
      </ul>
      <div className="flex flex-wrap items-end gap-3 text-sm">
        <label className="block">
          Base pan
          <select
            id="field-base-pan"
            className={inputClass}
            value={base?.id ?? 'none'}
            disabled={busy}
            onChange={(e) => void run({ op: 'base_pan', id: e.target.value })}
          >
            {pans.map((p) => (
              <option key={p.id} value={p.id}>
                {p.size ? `${p.name} (${p.size})` : p.name}
              </option>
            ))}
            <option value="none">No pan</option>
          </select>
        </label>
        <label className="block">
          Add equipment
          <select
            className={inputClass}
            value=""
            disabled={busy}
            onChange={(e) => {
              const value = e.target.value
              if (value === NEW_ITEM) openNewItem('')
              else if (value) void run({ op: 'add_equipment', equipment_id: Number(value) })
            }}
          >
            <option value="">Add equipment…</option>
            {rest.map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
              </option>
            ))}
            <option value={NEW_ITEM}>New item for the list…</option>
          </select>
        </label>
      </div>
      <p className="text-xs text-muted">
        Bowls and whisks aren’t Equipment: they stay plain words in the steps.
      </p>
      {newItem !== null && (
        <NewEquipmentForm
          key={newItem.n}
          initialName={newItem.name}
          busy={busy}
          onCancel={closeNewItem}
          onAdd={async (item) => {
            if (await run({ op: 'add_equipment', new: item })) closeNewItem()
          }}
        />
      )}
      <ErrorText error={error} />
    </Section>
  )
}

function EquipmentChip({
  item,
  sizes,
  run,
  busy,
}: {
  item: EquipmentItem
  sizes: string[]
  run: (edit: Edit) => Promise<ReviewDraft | undefined>
  busy: boolean
}) {
  const [size, setSize] = useState(item.size)
  const isPan = PAN_TYPES.includes(item.type)
  const linked = item.linked_from.length > 0
  const removeTitle = item.is_base_pan
    ? 'The Base pan can’t be removed: resize it, or switch to No pan'
    : linked
      ? `Linked from ${item.linked_from.join(', ')}. Edit those first.`
      : `Remove ${item.name}`

  function resize(next: string) {
    if (next !== item.size) void run({ op: 'resize_equipment', id: item.id, size: next })
  }

  return (
    <li
      id={`equipment-${item.id}`}
      tabIndex={-1}
      className={`flex items-center gap-2 rounded-full border py-0.5 pl-3 pr-1 text-sm ${item.is_base_pan ? 'border-ink' : 'border-line-strong'}`}
    >
      <span>{item.name}</span>
      {item.new && (
        <span className="rounded bg-accent-soft px-1 text-xs" title="Joins the Equipment list at Publish">
          new
        </span>
      )}
      {isPan &&
        (sizes.length > 0 ? (
          <select
            id={`equipment-${item.id}-size`}
            aria-label={`Size of ${item.name}`}
            className="rounded bg-seg px-1 py-0.5"
            value={item.size}
            disabled={busy}
            onChange={(e) => resize(e.target.value)}
          >
            <option value="">size?</option>
            {sizes.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        ) : (
          <input
            id={`equipment-${item.id}-size`}
            aria-label={`Size of ${item.name}`}
            className="w-24 rounded bg-seg px-1 py-0.5"
            placeholder={item.type === 'counted' ? '12 cups' : item.type === 'pot' ? 'size (optional)' : 'size?'}
            value={size}
            disabled={busy}
            onChange={(e) => setSize(e.target.value)}
            onBlur={() => resize(size.trim())}
            onKeyDown={(e) => {
              if (e.key === 'Enter') resize(size.trim())
            }}
          />
        ))}
      {item.is_base_pan && (
        <span className="text-xs text-muted">{item.proposed ? 'Base pan, proposed' : 'Base pan'}</span>
      )}
      <button
        type="button"
        aria-label={`Remove ${item.name}`}
        title={removeTitle}
        disabled={busy || item.is_base_pan || linked}
        className="h-6 w-6 rounded-full hover:bg-seg disabled:cursor-not-allowed disabled:text-faint disabled:hover:bg-transparent"
        onClick={() => void run({ op: 'remove_equipment', id: item.id })}
      >
        ×
      </button>
    </li>
  )
}

function NewEquipmentForm({
  initialName,
  busy,
  onAdd,
  onCancel,
}: {
  initialName: string
  busy: boolean
  onAdd: (item: { name: string; type: string; size: string }) => Promise<void>
  onCancel: () => void
}) {
  const [name, setName] = useState(initialName)
  const nameInput = useRef<HTMLInputElement>(null)
  useEffect(() => {
    nameInput.current?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
    nameInput.current?.focus({ preventScroll: true })
  }, [])
  const [type, setType] = useState('')
  const [size, setSize] = useState('')
  return (
    <form
      aria-label="New item for the list"
      className="space-y-3 rounded-2xl border border-line bg-card p-4 text-sm"
      onSubmit={(event) => {
        event.preventDefault()
        void onAdd({ name, type, size: type === 'shaped_pan' ? size : '' })
      }}
    >
      <label className="block">
        Name
        <input ref={nameInput} className={inputClass} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <fieldset className="flex flex-wrap gap-4">
        <legend>What is it?</legend>
        {[
          ['shaped_pan', 'A pan'],
          ['counted', 'A counted item (like a muffin tin)'],
          ['pot', 'A pot or saucepan (on the stove)'],
          ['other', 'Another tool'],
        ].map(([value, label]) => (
          <label key={value} className="flex items-center gap-1">
            <input
              type="radio"
              name="equipment-type"
              value={value}
              checked={type === value}
              onChange={() => setType(value)}
            />
            {label}
          </label>
        ))}
      </fieldset>
      {type === 'shaped_pan' && (
        <label className="block">
          Pan size
          <input
            className={inputClass}
            placeholder="10 inch"
            value={size}
            onChange={(e) => setSize(e.target.value)}
          />
        </label>
      )}
      <p className="text-xs text-muted">It joins your Equipment list when this Recipe is published.</p>
      <div className="space-y-2">
        <button className={cardButtonClass} type="submit" disabled={busy || !name.trim() || !type}>
          Add to this Recipe
        </button>
        <button type="button" className={cardSecondaryButtonClass} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}

// ---------- Ingredients ----------

function IngredientsEditor({ copy, save }: { copy: WorkingCopy; save: Save }) {
  return (
    <Section title="Ingredients" id="section-ingredients">
      {copy.groups.map((group) => (
        <div key={group.id} className="space-y-1">
          {group.name && <h4 className="font-medium">{group.name}</h4>}
          <ul className="divide-y divide-line">
            {group.lines.map((line) => (
              <LineRow key={line.id} line={line} copy={copy} save={save} />
            ))}
          </ul>
        </div>
      ))}
    </Section>
  )
}

// In the line's form: a value the Author didn't write, until they change it.
function LookedUp({ measure }: { measure: Measure }) {
  const about = measure.note ?? measure.source
  return about ? (
    <span className="ml-1 rounded bg-accent-soft px-1 align-middle text-xs" title={about}>
      {`looked up: ${about}`}
    </span>
  ) : null
}

// "Looked up: 214 g · source", linking to the page it came from.
function LookedUpValues({ values }: { values: LookedUp[] }) {
  if (values.length === 0) return null
  return (
    <div className="text-sm text-muted" data-testid="looked-up">
      {values.map((value, n) => (
        <span key={n} title={value.note}>
          {n > 0 && '; '}
          Looked up: {value.text} ·{' '}
          {value.source ? (
            <a className="underline" href={value.source} target="_blank" rel="noopener noreferrer">
              source
            </a>
          ) : (
            value.note
          )}
        </span>
      ))}
    </div>
  )
}

function LineRow({ line, copy, save }: { line: Line; copy: WorkingCopy; save: Save }) {
  const [editing, setEditing] = useState(false)
  const references = copy.references
  return (
    <li id={`line-${line.id}`} tabIndex={-1} className="py-2 outline-offset-2">
      {editing ? (
        <LineForm line={line} copy={copy} save={save} onDone={() => setEditing(false)} />
      ) : (
        <div className="flex items-start justify-between gap-3">
          <div>
            {line.amount && <strong>{line.amount}</strong>} {line.item}
            {line.brand && ` (${line.brand})`}
            {line.optional && ' (optional)'}
            {line.prep_note && (
              <>
                , <RefText text={line.prep_note} references={references} />
              </>
            )}
            {line.substitution_note && (
              <div className="text-sm text-muted">
                <RefText text={line.substitution_note} references={references} />
              </div>
            )}
            <LookedUpValues values={line.looked_up} />
          </div>
          <button
            type="button"
            className={iconButtonClass}
            aria-label={`Edit ${line.item}`}
            title={`Edit ${line.item}`}
            onClick={() => setEditing(true)}
          >
            <PencilIcon />
          </button>
        </div>
      )}
    </li>
  )
}

type MeasureDraft = { min: string; max: string; unit: string; unit_plural: string }
// What a line with no amount shows instead. A phrase not on the list is the Author's own (Other…).
const AMOUNT_PLACEHOLDERS = [
  'to taste',
  'as needed',
  'for dusting',
  'for greasing',
  'for garnish',
  'for serving',
  'a pinch',
  'a dash',
]
const OTHER_PHRASE = '__other'
const MEASURE_ROWS: { kind: Measure['kind']; label: string }[] = [
  { kind: 'weight', label: 'Weight (g)' },
  { kind: 'volume', label: 'Volume' },
  { kind: 'count', label: 'Count' },
]

function LineForm({
  line,
  copy,
  save,
  onDone,
}: {
  line: Line
  copy: WorkingCopy
  save: Save
  onDone: () => void
}) {
  const { run, error, busy } = useSaving(save)
  const [fields, setFields] = useState({
    item: line.item,
    item_plural: line.item_plural,
    brand: line.brand,
    prep_note: line.prep_note,
    substitution_note: line.substitution_note,
  })
  const saved = line.no_measure_phrase.trim()
  const [phraseChoice, setPhraseChoice] = useState(
    !saved || AMOUNT_PLACEHOLDERS.includes(saved) ? saved : OTHER_PHRASE,
  )
  const [otherPhrase, setOtherPhrase] = useState(phraseChoice === OTHER_PHRASE ? saved : '')
  const [optional, setOptional] = useState(line.optional)
  const [primary, setPrimary] = useState(line.primary)
  const [measures, setMeasures] = useState<Record<string, MeasureDraft>>(() =>
    Object.fromEntries(
      MEASURE_ROWS.map(({ kind }) => {
        const m = line.measures.find((x) => x.kind === kind)
        return [
          kind,
          {
            min: m ? String(m.min) : '',
            max: m && m.max > m.min ? String(m.max) : '',
            unit: m?.unit ?? (kind === 'volume' ? 'cup' : kind === 'weight' ? 'g' : ''),
            unit_plural: m?.unit_plural ?? '',
          },
        ]
      }),
    ),
  )
  const field = (key: keyof typeof fields) => ({
    value: fields[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement>) =>
      setFields({ ...fields, [key]: e.target.value }),
  })
  const setMeasure = (kind: string, change: Partial<MeasureDraft>) =>
    setMeasures({ ...measures, [kind]: { ...measures[kind], ...change } })

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    const filled = MEASURE_ROWS.filter(({ kind }) => measures[kind].min.trim())
    const sent = filled.map(({ kind }) => {
      const m = measures[kind]
      return {
        kind,
        min: Number(m.min),
        max: m.max.trim() ? Number(m.max) : Number(m.min),
        unit: kind === 'weight' ? 'g' : m.unit,
        unit_plural: kind === 'weight' ? 'g' : m.unit_plural || m.unit,
      }
    })
    const kinds = sent.map((m) => m.kind as string)
    const ok = await run({
      op: 'line',
      id: line.id,
      ...fields,
      no_measure_phrase: phraseChoice === OTHER_PHRASE ? otherPhrase.trim() : phraseChoice,
      optional,
      measures: sent,
      primary: kinds.includes(primary) ? primary : (kinds[0] ?? 'none'),
    })
    if (ok) onDone()
  }

  return (
    <form aria-label={`Edit ${line.item}`} className="space-y-3 text-sm" onSubmit={submit}>
      <fieldset className="space-y-2">
        <legend className="font-medium">Amount (required, unless you pick an Amount placeholder)</legend>
        {MEASURE_ROWS.map(({ kind, label }) => {
          const m = measures[kind]
          const source = line.measures.find((x) => x.kind === kind)
          return (
            <div key={kind} className="flex flex-wrap items-end gap-2">
              <label className="block w-24">
                {label}
                <input
                  className={inputClass}
                  type="number"
                  min="0"
                  step="any"
                  aria-label={`${label}, amount`}
                  value={m.min}
                  onChange={(e) => setMeasure(kind, { min: e.target.value })}
                />
              </label>
              <label className="block w-24">
                up to
                <input
                  className={inputClass}
                  type="number"
                  min="0"
                  step="any"
                  aria-label={`${label}, up to`}
                  value={m.max}
                  onChange={(e) => setMeasure(kind, { max: e.target.value })}
                />
              </label>
              {kind === 'volume' && (
                <select
                  aria-label="Volume unit"
                  className="rounded-field border border-line-strong bg-card px-2 py-2"
                  value={m.unit}
                  onChange={(e) => setMeasure(kind, { unit: e.target.value, unit_plural: e.target.value })}
                >
                  {['tsp', 'tbsp', 'cup'].map((u) => (
                    <option key={u}>{u}</option>
                  ))}
                </select>
              )}
              {kind === 'count' && (
                <>
                  <input
                    aria-label="Count unit"
                    placeholder="large"
                    className="w-24 rounded-field border border-line-strong bg-card px-2 py-2"
                    value={m.unit}
                    onChange={(e) => setMeasure(kind, { unit: e.target.value })}
                  />
                  <input
                    aria-label="Count unit, more than one"
                    placeholder="large"
                    className="w-24 rounded-field border border-line-strong bg-card px-2 py-2"
                    value={m.unit_plural}
                    onChange={(e) => setMeasure(kind, { unit_plural: e.target.value })}
                  />
                </>
              )}
              <label className="flex items-center gap-1 pb-2">
                <input
                  type="radio"
                  name={`${line.id}-primary`}
                  checked={primary === kind}
                  onChange={() => setPrimary(kind)}
                />
                main
              </label>
              {source && <LookedUp measure={source} />}
            </div>
          )
        })}
        <p className="text-xs text-muted">
          Change a looked-up value and it becomes yours. For a line like “to taste”, leave every
          amount empty and pick an Amount placeholder.
        </p>
      </fieldset>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="block">
          Item (required)
          <input className={inputClass} required {...field('item')} />
        </label>
        <label className="block">
          Item, more than one (optional: the Item if empty)
          <input className={inputClass} {...field('item_plural')} />
        </label>
        <label className="block">
          Brand (optional)
          <input className={inputClass} {...field('brand')} />
        </label>
        <div className="space-y-2">
          <label className="block">
            Amount placeholder (optional)
            <select
              className={inputClass}
              value={phraseChoice}
              onChange={(e) => setPhraseChoice(e.target.value)}
            >
              <option value="">None</option>
              {AMOUNT_PLACEHOLDERS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
              <option value={OTHER_PHRASE}>Other…</option>
            </select>
          </label>
          {phraseChoice === OTHER_PHRASE && (
            <input
              aria-label="Your own amount placeholder"
              className={inputClass}
              placeholder="a handful"
              value={otherPhrase}
              onChange={(e) => setOtherPhrase(e.target.value)}
            />
          )}
        </div>
        <LinkedText
          className="sm:col-span-2"
          label="Prep note (optional)"
          value={fields.prep_note}
          onChange={(prep_note) => setFields((was) => ({ ...was, prep_note }))}
          copy={copy}
          singleLine
        />
        <LinkedText
          className="sm:col-span-2"
          label="Substitution note (optional)"
          value={fields.substitution_note}
          onChange={(substitution_note) => setFields((was) => ({ ...was, substitution_note }))}
          copy={copy}
          singleLine
        />
      </div>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={optional} onChange={(e) => setOptional(e.target.checked)} />
        The reader can leave this ingredient out
      </label>
      <div className="flex items-center gap-3">
        <button className={buttonClass} type="submit" disabled={busy}>
          Save ingredient
        </button>
        <button type="button" className={secondaryButtonClass} onClick={onDone}>
          Cancel
        </button>
        <ErrorText error={error} />
      </div>
    </form>
  )
}

// ---------- Hobbyist Steps and References ----------

function Chip({
  reference,
  name,
  selected,
  onClick,
}: {
  reference: Reference
  name: string
  selected?: boolean
  onClick?: () => void
}) {
  const colour = CHIP_COLOURS[reference.kind] ?? 'bg-line-strong'
  const className = `rounded px-1 ${colour} ${selected ? 'ring-2 ring-ink' : ''}`
  const title = `${name}: ${kindName(reference.kind)}`
  return onClick ? (
    <button type="button" className={className} title={title} onClick={onClick}>
      {reference.label}
    </button>
  ) : (
    <span className={className} title={title}>
      {reference.label}
    </span>
  )
}

function RefText({
  text,
  references,
  selected,
  onSelect,
}: {
  text: string
  references: Record<string, Reference>
  selected?: string
  onSelect?: (ref: string) => void
}) {
  return (
    <>
      {splitReferences(text, references).map((piece, n) =>
        typeof piece === 'string' ? (
          piece
        ) : (
          <Chip
            key={n}
            reference={piece.reference}
            name={piece.ref}
            selected={selected === piece.ref}
            onClick={onSelect ? () => onSelect(piece.ref) : undefined}
          />
        ),
      )}
    </>
  )
}

// The editor for text with links (chips, and "@" to add one). TipTap loads only when a form
// with one opens, never on Reader pages.
const RefField = lazy(() => import('./RefField'))

function LinkedText({
  label,
  value,
  onChange,
  copy,
  singleLine = false,
  className = '',
}: {
  label: string
  value: string
  onChange: (text: string) => void
  copy: WorkingCopy
  singleLine?: boolean
  className?: string
}) {
  const labelId = useId()
  return (
    <div className={`block ${className}`}>
      {/* Like a <label>: a click on it goes to the field. */}
      <span
        id={labelId}
        onClick={() => document.querySelector<HTMLElement>(`[aria-labelledby="${labelId}"]`)?.focus()}
      >
        {label}
      </span>
      <Suspense
        fallback={
          <div className={`${inputClass} text-muted`} aria-busy="true">
            Loading…
          </div>
        }
      >
        <RefField
          labelledBy={labelId}
          value={value}
          onChange={onChange}
          references={copy.references}
          items={pickerItems(copy)}
          singleLine={singleLine}
        />
      </Suspense>
    </div>
  )
}

function StepsEditor({ copy, save }: { copy: WorkingCopy; save: Save }) {
  const [selected, setSelected] = useState<{ ref: string; step: number }>()
  return (
    <Section title="Your steps (Hobbyist)" id="section-steps">
      <p className="text-xs text-muted">
        Click a coloured link to change what it points to. Beginner and Expert are written from
        these steps; you never type them.
      </p>
      <ol className="space-y-3">
        {copy.method.map((step) => (
          <StepRow
            key={step.number}
            step={step}
            copy={copy}
            save={save}
            selected={selected?.step === step.number ? selected.ref : undefined}
            onSelect={(ref) =>
              setSelected(
                selected?.ref === ref && selected.step === step.number
                  ? undefined
                  : { ref, step: step.number },
              )
            }
            onDeselect={() => setSelected(undefined)}
          />
        ))}
      </ol>
    </Section>
  )
}

function StepRow({
  step,
  copy,
  save,
  selected,
  onSelect,
  onDeselect,
}: {
  step: WorkingCopy['method'][number]
  copy: WorkingCopy
  save: Save
  selected?: string
  onSelect: (ref: string) => void
  onDeselect: () => void
}) {
  const [editing, setEditing] = useState(false)
  const refs = copy.references
  return (
    <li id={`step-${step.number}`} tabIndex={-1} className="grid grid-cols-[1.75rem_1fr] gap-2 outline-offset-2">
      <span className="font-semibold text-muted">{step.number}</span>
      <div className="space-y-2">
        {editing ? (
          <StepForm step={step} copy={copy} save={save} onDone={() => setEditing(false)} />
        ) : (
          <>
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="leading-7">
                  <RefText text={step.text} references={refs} selected={selected} onSelect={onSelect} />
                </p>
                {step.substeps.length > 0 && (
                  <ol className="mt-1 space-y-1 border-l-2 border-line pl-3">
                    {step.substeps.map((sub, n) => (
                      <li key={n} className="leading-7">
                        <span className="mr-1 text-muted">{`${step.number}.${n + 1}`}</span>
                        <RefText text={sub} references={refs} selected={selected} onSelect={onSelect} />
                      </li>
                    ))}
                  </ol>
                )}
              </div>
              <button
                type="button"
                className={iconButtonClass}
                aria-label={`Edit step ${step.number}`}
                title={`Edit step ${step.number}`}
                onClick={() => setEditing(true)}
              >
                <PencilIcon />
              </button>
            </div>
            {selected && refs[selected] && (
              <ReferenceEditor
                key={selected}
                id={selected}
                reference={refs[selected]}
                copy={copy}
                save={save}
                onDone={onDeselect}
              />
            )}
          </>
        )}
      </div>
    </li>
  )
}

function StepForm({
  step,
  copy,
  save,
  onDone,
}: {
  step: WorkingCopy['method'][number]
  copy: WorkingCopy
  save: Save
  onDone: () => void
}) {
  const { run, error, busy } = useSaving(save)
  const [text, setText] = useState(step.text)
  // Each sub-step's editor keeps its own text, so a sub-step keeps its key when another goes.
  const nextKey = useRef(step.substeps.length)
  const [substeps, setSubsteps] = useState(() => step.substeps.map((text, key) => ({ key, text })))
  return (
    <form
      aria-label={`Edit step ${step.number}`}
      className="space-y-2 text-sm"
      onSubmit={async (event) => {
        event.preventDefault()
        const subs = substeps.map((s) => s.text)
        if (await run({ op: 'step', number: step.number, text, substeps: subs })) onDone()
      }}
    >
      <LinkedText label={`Step ${step.number}`} value={text} onChange={setText} copy={copy} />
      {substeps.map((sub, n) => (
        <div key={sub.key} className="flex items-start gap-2 pl-4">
          <LinkedText
            className="flex-1"
            label={`Step ${step.number}.${n + 1}`}
            value={sub.text}
            onChange={(text) =>
              setSubsteps((was) => was.map((s) => (s.key === sub.key ? { ...s, text } : s)))
            }
            copy={copy}
          />
          <button
            type="button"
            className={`${secondaryButtonClass} mt-6`}
            aria-label={`Remove step ${step.number}.${n + 1}`}
            onClick={() => setSubsteps((was) => was.filter((s) => s.key !== sub.key))}
          >
            Remove
          </button>
        </div>
      ))}
      <p className="text-xs text-muted">
        Links carry every amount, time and temperature, so type no numbers.
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <button className={buttonClass} type="submit" disabled={busy}>
          Save step
        </button>
        <button
          type="button"
          className={secondaryButtonClass}
          onClick={() => setSubsteps((was) => [...was, { key: nextKey.current++, text: '' }])}
        >
          Add a sub-step
        </button>
        <button type="button" className={secondaryButtonClass} onClick={onDone}>
          Cancel
        </button>
        <ErrorText error={error} />
      </div>
    </form>
  )
}

const FRACTIONS: [number, string][] = [
  [1, 'all of it'],
  [0.75, 'three-quarters'],
  [2 / 3, 'two-thirds'],
  [0.5, 'half'],
  [1 / 3, 'a third'],
  [0.25, 'a quarter'],
]

function ReferenceEditor({
  id,
  reference,
  copy,
  save,
  onDone,
}: {
  id: string
  reference: Reference
  copy: WorkingCopy
  save: Save
  onDone: () => void
}) {
  const { run, error, busy } = useSaving(save)
  const [target, setTarget] = useState(reference.target ?? '')
  const [fraction, setFraction] = useState(reference.fraction ?? 1)
  const [min, setMin] = useState(String(reference.min ?? ''))
  const [max, setMax] = useState(String(reference.max ?? ''))
  const [convection, setConvection] = useState(reference.convection ? String(reference.convection) : '')
  const [unit, setUnit] = useState(reference.unit ?? '')
  const kind = reference.kind

  const targets: [string, string][] =
    kind === 'ingredient'
      ? copy.groups.flatMap((g) => g.lines.map((l): [string, string] => [l.id, l.item]))
      : kind === 'group'
        ? copy.groups.map((g): [string, string] => [g.id, g.name || 'All the ingredients'])
        : kind === 'equipment'
          ? copy.equipment.map((e): [string, string] => [e.id, e.name])
          : []
  const fractions = FRACTIONS.some(([v]) => Math.abs(v - fraction) < 1e-6)
    ? FRACTIONS
    : [...FRACTIONS, [fraction, String(Math.round(fraction * 100) / 100)] as [number, string]]

  function edit(): Edit {
    if (kind === 'ingredient') return { op: 'reference', id, target, fraction }
    if (targets.length > 0) return { op: 'reference', id, target }
    return {
      op: 'reference',
      id,
      min: Number(min),
      max: max.trim() ? Number(max) : Number(min),
      ...(kind === 'temperature' ? { convection: convection.trim() ? Number(convection) : 0 } : {}),
      ...(kind === 'fixed_amount' ? { unit } : {}),
    }
  }

  return (
    <form
      aria-label={`Link ${reference.label}`}
      className="flex flex-wrap items-end gap-3 rounded-2xl border border-ink bg-card p-4 text-sm"
      onSubmit={async (event) => {
        event.preventDefault()
        if (await run(edit())) onDone()
      }}
    >
      <span className="font-medium">{`This ${kindName(kind)} link`}</span>
      {targets.length > 0 ? (
        <label className="block">
          points to
          <select className={inputClass} value={target} onChange={(e) => setTarget(e.target.value)}>
            {targets.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <>
          <label className="block w-24">
            {kind === 'temperature' ? '°F' : kind === 'duration' ? 'Minutes' : 'Value'}
            <input className={inputClass} type="number" min="0" step="any" value={min} onChange={(e) => setMin(e.target.value)} />
          </label>
          <label className="block w-24">
            up to
            <input className={inputClass} type="number" min="0" step="any" value={max} onChange={(e) => setMax(e.target.value)} />
          </label>
          {kind === 'fixed_amount' && (
            <label className="block w-48">
              then the words
              <input className={inputClass} value={unit} placeholder="cups of water" onChange={(e) => setUnit(e.target.value)} />
            </label>
          )}
          {kind === 'temperature' && (
            <label className="block w-28">
              Convection °F
              <input
                className={inputClass}
                type="number"
                min="0"
                step="any"
                value={convection}
                onChange={(e) => setConvection(e.target.value)}
              />
            </label>
          )}
        </>
      )}
      {kind === 'ingredient' && (
        <label className="block">
          amount used
          <select
            className={inputClass}
            value={String(fraction)}
            onChange={(e) => setFraction(Number(e.target.value))}
          >
            {fractions.map(([value, label]) => (
              <option key={value} value={String(value)}>
                {label}
              </option>
            ))}
          </select>
        </label>
      )}
      <button
        className={cardButtonClass}
        type="submit"
        disabled={busy || (targets.length === 0 && !min.trim())}
      >
        Save link
      </button>
      <button type="button" className={cardSecondaryButtonClass} onClick={onDone}>
        Close
      </button>
      <ErrorText error={error} />
    </form>
  )
}
