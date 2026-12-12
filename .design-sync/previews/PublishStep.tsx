import { PublishStep } from 'recipes-web'
import { DRAFT, noop } from '../samples'

export const Ready = () => <PublishStep mustFix={[]} onPublish={noop} />
export const MustFix = () => <PublishStep mustFix={DRAFT.working_copy!.issues.must_fix} onPublish={noop} />
export const Refused = () => (
  <PublishStep
    mustFix={[]}
    onPublish={noop}
    refusal={{ message: "Couldn't publish yet.", reasons: ['The Expert Revision is out of date: write it again.'] }}
  />
)
export const PublishChanges = () => <PublishStep mustFix={[]} onPublish={noop} action="Publish changes" status={{ state: 'rewriting', levels: ['expert'], reasons: [] }} />
