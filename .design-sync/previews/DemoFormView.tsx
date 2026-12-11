import { DemoFormView } from 'recipes-web'
import { noop } from '../samples'

const recipe = 'Fudgy Brownies\n\n170 g butter\n250 g sugar\n3 eggs\n60 g cocoa\n\n1. Melt the butter with the sugar.\n2. Beat in the eggs, then the cocoa.\n3. Bake at 350°F for 28 minutes.'
export const Ready = () => (
  <DemoFormView text={recipe} used={1} limit={5} ready starting={false} running={false} error="" onTextChange={noop} onStart={noop} />
)
export const Running = () => (
  <DemoFormView text={recipe} used={2} limit={5} ready starting={false} running error="" onTextChange={noop} onStart={noop} />
)
export const DemosExhausted = () => (
  <DemoFormView text="" used={5} limit={5} ready={false} starting={false} running={false} error="" onTextChange={noop} onStart={noop} />
)
