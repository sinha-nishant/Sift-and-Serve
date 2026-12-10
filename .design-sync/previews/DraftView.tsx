import { DraftView, DraftStepsView, PhotoStepView } from 'recipes-web'
import { PHOTO, PROCESSING, noop, resolved, REVIEWED } from '../samples'

const steps = {
  id: '11', error: '', clocks: {}, stale: false, generation: 0, retrying: '', writing: false, writeError: '',
  publishing: false, editing: false, save: resolved(REVIEWED), changeNote: resolved(undefined),
  saveOverrides: resolved(REVIEWED), onShow: noop, onReload: noop, onEdit: noop, onPublish: noop, onWrite: noop,
  onRewrite: resolved(undefined), onRetry: noop, onDiscard: resolved(undefined), onPaste: resolved(undefined),
  photo: (editable: boolean) => <PhotoStepView title="Pão de Queijo" editable={editable} photo={PHOTO} uploading={false} error="" onChoose={noop} />,
}
export const Processing = () => (
  <DraftView author={{ kind: 'signed-in', email: 'author@example.com' } as const}>
    <DraftStepsView {...steps} draft={PROCESSING} />
  </DraftView>
)
export const Refused = () => <DraftView author={{ kind: 'refused', detail: 'Only the Author can use the Admin area.' }} />
