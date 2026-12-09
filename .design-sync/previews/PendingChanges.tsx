import { PendingChanges } from 'recipes-web'
import { PENDING, noop, resolved } from '../samples'

export const Published = () => <PendingChanges draft={PENDING} onDiscard={resolved(undefined)} onPaste={resolved(undefined)} onPasted={noop} />
export const Unpublished = () => (
  <PendingChanges
    draft={{ ...PENDING, recipe: { ...PENDING.recipe, state: 'unpublished' } }}
    onDiscard={resolved(undefined)}
    onPaste={resolved(undefined)}
    onPasted={noop}
  />
)
