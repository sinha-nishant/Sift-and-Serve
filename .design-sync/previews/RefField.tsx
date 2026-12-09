import { RefField } from 'recipes-web'
import { DRAFT, noop } from '../samples'

const references = DRAFT.working_copy!.references
export const Step = () => (
  <div>
    <p id="step-label" className="font-medium">Step 2</p>
    <RefField value={DRAFT.working_copy!.method[1].text} onChange={noop} references={references} items={[]} labelledBy="step-label" />
  </div>
)
export const Note = () => (
  <div>
    <p id="note-label" className="font-medium">Prep note</p>
    <RefField value="warm the {r2} first" onChange={noop} references={references} items={[]} labelledBy="note-label" singleLine />
  </div>
)
