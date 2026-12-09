import { RevisionSteps } from 'recipes-web'
import { BEGINNER, EXPERT, DRAFT } from '../samples'

const references = DRAFT.working_copy!.references
export const Beginner = () => <RevisionSteps title="Beginner" revision={BEGINNER} references={references} />
export const Expert = () => <RevisionSteps title="Expert" revision={EXPERT} references={references} />
export const NotWritten = () => <RevisionSteps title="Beginner" revision={undefined} references={references} />
