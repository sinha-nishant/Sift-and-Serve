import { NewRecipeView } from 'recipes-web'
import { noop } from '../samples'

const text = 'Pão de Queijo\n\n500 g tapioca flour\n250 ml milk\n120 ml oil\n2 eggs\n200 g grated cheese\n\nBring the milk and oil to a boil, pour over the flour…'
export const Empty = () => <NewRecipeView author={{ kind: 'signed-in', email: 'author@example.com' } as const} text="" busy={false} error="" onTextChange={noop} onSubmit={noop} />
export const Pasted = () => <NewRecipeView author={{ kind: 'signed-in', email: 'author@example.com' } as const} text={text} busy={false} error="" onTextChange={noop} onSubmit={noop} />
export const Failed = () => (
  <NewRecipeView author={{ kind: 'signed-in', email: 'author@example.com' } as const} text={text} busy={false} error="Processing couldn't start. Try again." onTextChange={noop} onSubmit={noop} />
)
