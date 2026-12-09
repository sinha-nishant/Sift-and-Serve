import { PublishedStep } from 'recipes-web'
import { noop } from '../samples'

export const Published = () => <PublishedStep slug="pao-de-queijo" onEdit={noop} editing={false} />
export const Opening = () => <PublishedStep slug="pao-de-queijo" onEdit={noop} editing />
