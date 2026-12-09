import { HomeView } from 'recipes-web'
import { CARDS, noop } from '../samples'

export const AllRecipes = () => <HomeView state={{ kind: 'found', cards: CARDS }} category="" sort="newest" onChoose={noop} />
export const OneCategory = () => <HomeView state={{ kind: 'found', cards: CARDS }} category="Breads" sort="az" onChoose={noop} />
export const Loading = () => <HomeView state={{ kind: 'loading' }} category="" sort="newest" onChoose={noop} />
export const Failed = () => <HomeView state={{ kind: 'failed' }} category="" sort="newest" onChoose={noop} />
