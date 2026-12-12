import { CompareLevels } from 'recipes-web'
import { DRAFT, REVIEWED, noop, resolved } from '../samples'

const props = { writing: false, error: '', onWrite: noop, onRewrite: resolved(undefined), onChangeNote: resolved(undefined) }
export const NotStarted = () => <CompareLevels {...props} draft={DRAFT} />
export const Written = () => <CompareLevels {...props} draft={REVIEWED} />
