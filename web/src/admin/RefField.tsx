import { shift } from '@floating-ui/dom'
import { Extension, type Range } from '@tiptap/core'
import Document from '@tiptap/extension-document'
import Mention, { type MentionNodeAttrs } from '@tiptap/extension-mention'
import Paragraph from '@tiptap/extension-paragraph'
import Text from '@tiptap/extension-text'
import { UndoRedo } from '@tiptap/extensions/undo-redo'
import { Slice } from '@tiptap/pm/model'
import { EditorContent, useEditor, type Editor, type UseEditorOptions } from '@tiptap/react'
import type { SuggestionKeyDownProps, SuggestionProps } from '@tiptap/suggestion'
import {
  Fragment,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react'
import { createPortal } from 'react-dom'
import { secondaryButtonClass } from '../buttons'
import { CHIP_COLOURS } from './chipColours'
import type { Reference } from './drafts'
import {
  docToText,
  filterItems,
  kindHeading,
  REFERENCE_NODE,
  textToDoc,
  type PickerItem,
} from './refDoc'
import { inputClass } from './ui'

// Text with References as chips (Review): the Author types words, and "@" or "/" opens a list
// of the Recipe's References to insert. A chip is one piece: Backspace takes the whole chip,
// and clicking it says what it links to. What is saved is still the "{rN}" text.
//
// TipTap is heavy, so Review loads this file only when a form with one opens (React.lazy).

export type RefFieldProps = {
  value: string
  onChange: (text: string) => void
  references: Record<string, Reference>
  items: PickerItem[]
  // The id of the element naming the field.
  labelledBy: string
  id?: string
  // A prep or Substitution note: one line, so Enter does nothing and pasted lines are joined.
  singleLine?: boolean
}

type Picker = { props: SuggestionProps<PickerItem, MentionNodeAttrs>; element: HTMLElement; active: number }

const chipClass = (kind: string) => `rounded px-1 ${CHIP_COLOURS[kind] ?? 'bg-stone-200'}`
// In the text, a chip never breaks across lines (TipTap’s own CSS says otherwise, hence the !).
const textChipClass = (kind: string) => `${chipClass(kind)} whitespace-nowrap!`

type Latest = Pick<RefFieldProps, 'references' | 'items' | 'onChange' | 'singleLine'>
// What the editor's handlers read, kept current after each render.
class Box {
  latest: Latest
  picker: Picker | null = null
  constructor(latest: Latest) {
    this.latest = latest
  }
  update(latest: Latest, picker: Picker | null) {
    this.latest = latest
    this.picker = picker
  }
}
type Context = {
  box: Box
  setPicker: Dispatch<SetStateAction<Picker | null>>
  id?: string
  labelledBy: string
  singleLine: boolean
}

// The editor's options, made once per field.
function editorOptions(ctx: Context): UseEditorOptions {
  return {
    shouldRerenderOnTransaction: false,
    extensions: [
      Document,
      Paragraph,
      Text,
      UndoRedo,
      Mention.extend({ name: REFERENCE_NODE }).configure({
        deleteTriggerWithBackspace: true,
        renderText: ({ node }) => `{${node.attrs.id}}`,
        renderHTML: ({ node, options }) => {
          const ref = ctx.box.latest.references[node.attrs.id as string]
          const item = ctx.box.latest.items.find((x) => x.id === node.attrs.id)
          return [
            'span',
            {
              ...options.HTMLAttributes,
              class: textChipClass(ref?.kind ?? ''),
              title: item ? `${item.text} (${kindHeading(item.kind)})` : undefined,
            },
            ref?.label ?? `{${node.attrs.id}}`,
          ]
        },
        suggestions: ['@', '/'].map((char) => ({
          char,
          items: ({ query }: { query: string }) => filterItems(ctx.box.latest.items, query),
          command: ({ editor, range, props }: { editor: Editor; range: Range; props: MentionNodeAttrs }) => {
            // A space after the chip, unless a space or punctuation follows already.
            const end = Math.min(range.to + 1, editor.state.doc.content.size - 1)
            const after = editor.state.doc.textBetween(range.to, end)
            editor
              .chain()
              .focus()
              .insertContentAt(range, [
                { type: REFERENCE_NODE, attrs: { id: props.id, mentionSuggestionChar: char } },
                ...(/^[\s.,;:!?)]/.test(after) ? [] : [{ type: 'text', text: ' ' }]),
              ])
              .run()
          },
          floatingUi: { middleware: [shift({ padding: 8 })] },
          render: () => {
            let unmount: (() => void) | undefined
            return {
              onStart: (props: SuggestionProps<PickerItem, MentionNodeAttrs>) => {
                const element = document.createElement('div')
                element.className = 'z-50'
                unmount = props.mount(element)
                ctx.setPicker({ props, element, active: 0 })
              },
              onUpdate: (props: SuggestionProps<PickerItem, MentionNodeAttrs>) =>
                ctx.setPicker((was) => (was ? { ...was, props, active: 0 } : was)),
              onExit: () => {
                unmount?.()
                ctx.setPicker(null)
              },
              onKeyDown: ({ event }: SuggestionKeyDownProps) => {
                const open = ctx.box.picker
                if (!open) return false
                const count = open.props.items.length
                if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                  if (count === 0) return true
                  const step = event.key === 'ArrowDown' ? 1 : -1
                  ctx.setPicker({ ...open, active: (open.active + step + count) % count })
                  return true
                }
                if ((event.key === 'Enter' || event.key === 'Tab') && count > 0) {
                  open.props.command({ id: (open.props.items[open.active] ?? open.props.items[0]).id })
                  return true
                }
                return false
              },
            }
          },
        })),
      }),
      Extension.create({
        name: 'singleLine',
        addKeyboardShortcuts: () => ({
          Enter: () => ctx.box.latest.singleLine === true,
          'Shift-Enter': () => ctx.box.latest.singleLine === true,
        }),
      }),
    ],
    editorProps: {
      attributes: {
        ...(ctx.id ? { id: ctx.id } : {}),
        role: 'textbox',
        'aria-labelledby': ctx.labelledBy,
        'aria-multiline': String(!ctx.singleLine),
        autocapitalize: 'sentences',
        spellcheck: 'true',
        class: `${inputClass} whitespace-pre-wrap break-words text-base leading-7 sm:text-sm ${ctx.singleLine ? '' : 'min-h-20'} focus:outline-2 focus:outline-stone-900`,
      },
      // Pasted text comes in plain; any "{rN}" in it becomes a chip.
      handlePaste: (view, event) => {
        const pasted = event.clipboardData?.getData('text/plain')
        if (pasted === undefined) return false
        const lines = pasted.replace(/\r\n?/g, '\n')
        const text = ctx.box.latest.singleLine ? lines.replace(/\s*\n\s*/g, ' ') : lines
        const doc = view.state.schema.nodeFromJSON(
          textToDoc(text, (ref) => ref in ctx.box.latest.references),
        )
        view.dispatch(view.state.tr.replaceSelection(new Slice(doc.content, 1, 1)).scrollIntoView())
        return true
      },
    },
    onUpdate: ({ editor }) => ctx.box.latest.onChange(docToText(editor.getJSON())),
  }
}

export default function RefField({
  value,
  onChange,
  references,
  items,
  labelledBy,
  id,
  singleLine = false,
}: RefFieldProps) {
  const [picker, setPicker] = useState<Picker | null>(null)
  // The editor is made once; its handlers read the props and the picker from here.
  const [box] = useState(() => new Box({ references, items, onChange, singleLine }))
  useLayoutEffect(() => {
    box.update({ references, items, onChange, singleLine }, picker)
  })
  // The chip whose link is shown under the field, by name ("r4").
  const [shown, setShown] = useState<string>()
  const [options] = useState(() => ({
    ...editorOptions({ box, setPicker, id, labelledBy, singleLine }),
    content: textToDoc(value, (ref) => ref in references),
  }))
  const editor = useEditor(options)

  // Opens the picker where the cursor is (for a phone, where "@" is a keyboard away).
  function addLink() {
    editor
      .chain()
      .focus()
      .command(({ tr, state }) => {
        const before = state.selection.$from.nodeBefore
        const spaced = !before || (before.isText && /\s$/.test(before.text ?? ''))
        tr.insertText(spaced ? '@' : ' @')
        return true
      })
      .run()
  }

  const shownRef = shown ? references[shown] : undefined
  const shownItem = items.find((x) => x.id === shown)
  return (
    <div className="space-y-1">
      {/* A click (or tap) on a chip says what it links to. */}
      <EditorContent
        editor={editor}
        className="[&_[data-type=reference]]:cursor-pointer"
        onClick={(event) => {
          const chip = (event.target as Element).closest(`[data-type="${REFERENCE_NODE}"]`)
          const ref = chip?.getAttribute('data-id')
          if (ref) setShown(ref)
        }}
      />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <button
          type="button"
          className={secondaryButtonClass}
          onMouseDown={(e) => e.preventDefault()}
          onClick={addLink}
        >
          Add a link
        </button>
        <span className="text-xs text-stone-500">
          Or type @ or / for an ingredient, pan, time, temperature or amount.
        </span>
      </div>
      {shownRef && (
        <div className="flex items-start justify-between gap-2 rounded border border-stone-200 p-2 text-sm">
          <p role="status">
            <span className={chipClass(shownRef.kind)}>{shownRef.label}</span>
            {` links to ${shownItem?.text ?? shownRef.label} (${kindHeading(shownRef.kind)}). To change it, save, then click it in the step.`}
          </p>
          <button
            type="button"
            aria-label="Close"
            className="h-6 w-6 shrink-0 rounded-full hover:bg-stone-100"
            onClick={() => setShown(undefined)}
          >
            ×
          </button>
        </div>
      )}
      {picker &&
        createPortal(
          <PickerList picker={picker} onActive={(n) => setPicker({ ...picker, active: n })} />,
          picker.element,
        )}
    </div>
  )
}

function PickerList({ picker, onActive }: { picker: Picker; onActive: (n: number) => void }) {
  const { items, query, command } = picker.props
  const list = useRef<HTMLDivElement>(null)
  const active = useRef<HTMLLIElement>(null)
  // Keeps the highlighted item in view by scrolling the list only, never the page (which
  // scrollIntoView would also scroll, moving the field away on a phone).
  useEffect(() => {
    const box = list.current
    const item = active.current
    if (!box || !item) return
    if (item.offsetTop < box.scrollTop) box.scrollTop = item.offsetTop
    else if (item.offsetTop + item.offsetHeight > box.scrollTop + box.clientHeight)
      box.scrollTop = item.offsetTop + item.offsetHeight - box.clientHeight
  }, [picker.active])
  const kinds = [...new Set(items.map((x) => x.kind))]
  return (
    <div
      ref={list}
      role="listbox"
      aria-label="Links"
      className="relative max-h-[40vh] w-[min(22rem,calc(100vw-1rem))] overflow-y-auto rounded border border-stone-300 bg-white p-1 text-sm shadow-lg"
      // Keeps the editor focused (and a phone's keyboard up) while picking.
      onMouseDown={(e) => e.preventDefault()}
    >
      {items.length === 0 ? (
        <p className="p-2 text-stone-600">
          {`Nothing matches “${query}”. Links are made when the recipe is processed; new ones can't be added here.`}
        </p>
      ) : (
        kinds.map((kind) => (
          <Fragment key={kind}>
            <p className="px-2 pt-2 pb-1 text-xs font-semibold text-stone-500" aria-hidden="true">
              {kindHeading(kind)}
            </p>
            <ul>
              {items.map((item, n) =>
                item.kind === kind ? (
                  <li
                    key={item.id}
                    ref={n === picker.active ? active : undefined}
                    role="option"
                    aria-selected={n === picker.active}
                    className={`flex min-h-10 cursor-pointer items-center gap-2 rounded px-2 py-1 ${n === picker.active ? 'bg-stone-100' : ''}`}
                    onMouseEnter={() => onActive(n)}
                    onClick={() => command({ id: item.id })}
                  >
                    <span className={chipClass(kind)}>{item.text}</span>
                  </li>
                ) : null,
              )}
            </ul>
          </Fragment>
        ))
      )}
    </div>
  )
}
