import { CategoriesView } from 'recipes-web'
import { CATEGORIES, resolved } from '../samples'

const rename = resolved(CATEGORIES[0])
export const Categories = () => <CategoriesView author={{ kind: 'signed-in', email: 'author@example.com' } as const} categories={CATEGORIES} rename={rename} />
export const Empty = () => <CategoriesView author={{ kind: 'signed-in', email: 'author@example.com' } as const} categories={[]} rename={rename} />
export const Loading = () => <CategoriesView author={{ kind: 'signed-in', email: 'author@example.com' } as const} categories={null} rename={rename} />
