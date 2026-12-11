import { VersionView } from 'recipes-web'
import { VERSION, VERSION_LIST, noop } from '../samples'

const props = { id: '11', number: '3', loading: false, problem: '', error: '', restoring: false, onRestore: noop }
export const Version = () => <VersionView {...props} version={VERSION} recipe={VERSION_LIST.recipe} />
export const ReplacesPending = () => (
  <VersionView {...props} version={VERSION} recipe={{ ...VERSION_LIST.recipe, pending_changes: true }} />
)
