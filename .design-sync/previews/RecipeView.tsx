import { RecipeView } from 'recipes-web'
import { BROWNIES, noop } from '../samples'

const choices = { level: 'hobbyist', factor: 1, grams: true } as const
export const Brownies = () => (
  <RecipeView loaded={{ kind: 'found', recipe: BROWNIES }} choices={choices} busy={false} switchFailed={false} onChoose={noop} />
)
export const BrowniesFailed = () => (
  <RecipeView loaded={{ kind: 'found', recipe: BROWNIES }} choices={{ ...choices, level: 'beginner' }} busy={false} switchFailed onChoose={noop} />
)
export const Missing = () => <RecipeView loaded={{ kind: 'missing' }} choices={choices} busy={false} switchFailed={false} onChoose={noop} />
export const Loading = () => <RecipeView loaded={undefined} choices={choices} busy switchFailed={false} onChoose={noop} />
