import { DemoView, DemoFormView } from 'recipes-web'
import { noop, stubTurnstile } from '../samples'

stubTurnstile()

const form = (
  <DemoFormView text="" used={1} limit={5} ready starting={false} running={false} error="" onTextChange={noop} onStart={noop} />
)
export const Available = () => (
  <DemoView
    config={{ kind: 'loaded', config: { available: true, siteKey: 'sample', used: 1, limit: 5, chat: true } }}
    finished={{ slug: 'brownie-recipe-to-share', title: 'Brownies' }}
  >
    {form}
  </DemoView>
)
export const Unavailable = () => (
  <DemoView config={{ kind: 'loaded', config: { available: false, siteKey: null, used: 0, limit: 5, chat: false } }} />
)
export const Loading = () => <DemoView config={{ kind: 'loading' }} />
