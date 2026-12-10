import { DraftStepsView, PhotoStepView } from 'recipes-web'
import { PHOTO, PROCESSING, REVIEWED, PENDING, noop, resolved } from '../samples'

const steps = {
  id: '11', error: '', clocks: {}, stale: false, generation: 0, retrying: '', writing: false, writeError: '',
  publishing: false, editing: false, save: resolved(REVIEWED), changeNote: resolved(undefined),
  saveOverrides: resolved(REVIEWED), onShow: noop, onReload: noop, onEdit: noop, onPublish: noop, onWrite: noop,
  onRewrite: resolved(undefined), onRetry: noop, onDiscard: resolved(undefined), onPaste: resolved(undefined),
  photo: (editable: boolean) => <PhotoStepView title="Pão de Queijo" editable={editable} photo={PHOTO} uploading={false} error="" onChoose={noop} />,
}
export const Processing = () => <DraftStepsView {...steps} draft={PROCESSING} />
export const Reviewing = () => <DraftStepsView {...steps} draft={REVIEWED} />
export const PendingChanges = () => <DraftStepsView {...steps} draft={PENDING} />
