import { EditView } from 'recipes-web'

export const Opening = () => <EditView author={{ kind: 'signed-in', email: 'author@example.com' } as const} />
export const Failed = () => <EditView author={{ kind: 'signed-in', email: 'author@example.com' } as const} error="No published Recipe at that address." />
