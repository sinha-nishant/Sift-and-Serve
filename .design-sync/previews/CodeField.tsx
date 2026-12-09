import { CodeField } from 'recipes-web'
import { noop } from '../samples'

export const Empty = () => <CodeField value="" onChange={noop} />
export const Typed = () => <CodeField value="482913" onChange={noop} />
