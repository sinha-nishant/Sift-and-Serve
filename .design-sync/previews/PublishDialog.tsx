import { DialogFrame, PublishDialog } from 'recipes-web'
import { PHOTO_URL, noop } from '../samples'

export const Publishing = () => (
  <DialogFrame height={420}>
    <PublishDialog inline shown={{ kind: 'publishing', title: 'Pão de Queijo' }} onDone={noop} />
  </DialogFrame>
)
export const Live = () => (
  <DialogFrame height={520}>
    <PublishDialog
      inline
      shown={{ kind: 'live', title: 'Pão de Queijo', slug: 'pao-de-queijo', photo: PHOTO_URL, changes: false }}
      onDone={noop}
    />
  </DialogFrame>
)
export const ChangesLive = () => (
  <DialogFrame height={520}>
    <PublishDialog
      inline
      shown={{ kind: 'live', title: 'Pão de Queijo', slug: 'pao-de-queijo', photo: PHOTO_URL, changes: true }}
      onDone={noop}
    />
  </DialogFrame>
)
export const LiveWithoutPhoto = () => (
  <DialogFrame height={420}>
    <PublishDialog
      inline
      shown={{ kind: 'live', title: 'Rosemary Focaccia', slug: 'rosemary-focaccia', photo: null, changes: false }}
      onDone={noop}
    />
  </DialogFrame>
)
