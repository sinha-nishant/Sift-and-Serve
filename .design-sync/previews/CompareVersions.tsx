import { CompareVersions } from 'recipes-web'
import { DRAFT, REVIEWED, noop, resolved } from '../samples'

const props = { writing: false, error: '', onWrite: noop, onRewrite: resolved(undefined), onChangeNote: resolved(undefined) }
export const NotStarted = () => <CompareVersions {...props} draft={DRAFT} />
export const Written = () => <CompareVersions {...props} draft={REVIEWED} />
