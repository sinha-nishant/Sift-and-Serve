import { JoinView } from 'recipes-web'
import { resolved, stubTurnstile } from '../samples'

stubTurnstile()

const send = resolved(undefined)
export const Open = () => <JoinView config={{ available: true, siteKey: 'sample' }} send={send} />
export const Closed = () => <JoinView config={{ available: false, siteKey: null }} send={send} />
export const Loading = () => <JoinView config="loading" send={send} />
export const Failed = () => <JoinView config="failed" send={send} />
