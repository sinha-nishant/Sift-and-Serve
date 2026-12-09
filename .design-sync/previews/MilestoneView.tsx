import { MilestoneView } from 'recipes-web'
import { MILESTONE, MILESTONE_LIST, noop } from '../samples'

const props = { id: '11', number: '3', loading: false, problem: '', error: '', restoring: false, onRestore: noop }
export const Milestone = () => <MilestoneView {...props} milestone={MILESTONE} recipe={MILESTONE_LIST.recipe} />
export const ReplacesPending = () => (
  <MilestoneView {...props} milestone={MILESTONE} recipe={{ ...MILESTONE_LIST.recipe, pending_changes: true }} />
)
