import { VersionsView } from 'recipes-web'
import { VERSION_LIST } from '../samples'

export const Versions = () => <VersionsView id="11" loading={false} error="" list={VERSION_LIST} />
export const None = () => <VersionsView id="11" loading={false} error="" list={{ ...VERSION_LIST, versions: [] }} />
export const Loading = () => <VersionsView id="11" loading error="" />
