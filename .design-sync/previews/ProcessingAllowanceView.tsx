import { ProcessingAllowanceView } from 'recipes-web'
import { ALLOWANCE } from '../samples'

// Renders nothing while loading and for the Admin (allowance: null), who has no allowance.
export const Used = () => <ProcessingAllowanceView allowance={ALLOWANCE} />
export const AllUsed = () => <ProcessingAllowanceView allowance={{ used: 20, allowance: 20 }} />
export const Unavailable = () => <ProcessingAllowanceView error="Network error" />
