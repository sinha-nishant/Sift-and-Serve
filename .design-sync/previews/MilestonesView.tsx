import { MilestonesView } from 'recipes-web'
import { MILESTONE_LIST } from '../samples'

export const Milestones = () => <MilestonesView id="11" loading={false} error="" list={MILESTONE_LIST} />
export const None = () => <MilestonesView id="11" loading={false} error="" list={{ ...MILESTONE_LIST, milestones: [] }} />
export const Loading = () => <MilestonesView id="11" loading error="" />
