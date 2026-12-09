import { ReviewView } from 'recipes-web'
import { DRAFT, noop, resolved } from '../samples'

export const Review = () => <ReviewView draft={DRAFT} save={resolved(DRAFT)} stale={false} onReload={noop} />
export const ChangedElsewhere = () => <ReviewView draft={DRAFT} save={resolved(DRAFT)} stale onReload={noop} />
