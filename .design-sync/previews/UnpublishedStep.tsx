import { UnpublishedStep } from 'recipes-web'
import { noop } from '../samples'

export const Default = () => <UnpublishedStep onEdit={noop} editing={false} />
export const Opening = () => <UnpublishedStep onEdit={noop} editing />
/** With pending changes: no Edit, they are already open below it. */
export const WithChanges = () => <UnpublishedStep editing={false} />
export const Rewriting = () => (
  <UnpublishedStep editing={false} status={{ state: 'rewriting', levels: ['beginner', 'expert'], reasons: [] }} />
)
export const NeedsAttention = () => (
  <UnpublishedStep
    editing={false}
    status={{
      state: 'needs_attention',
      levels: ['expert'],
      reasons: ['The Expert Revision couldn’t be written again. Retry it, then republish.'],
    }}
  />
)
