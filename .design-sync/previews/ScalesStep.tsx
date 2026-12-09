import { ScalesStep } from 'recipes-web'
import { SCALES, REVIEWED, noop, resolved } from '../samples'

export const Scales = () => <ScalesStep scales={SCALES} save={resolved(REVIEWED)} onSaved={noop} />
