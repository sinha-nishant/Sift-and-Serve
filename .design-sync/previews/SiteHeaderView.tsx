import { SiteHeaderView } from 'recipes-web'
import { noop } from '../samples'

const author = { kind: 'signed-in', firstName: 'Ana', email: 'ana@example.com', isAdmin: false } as const
const admin = { kind: 'signed-in', firstName: 'Sam', email: 'admin@example.com', isAdmin: true } as const

export const ReaderSignedOut = () => <SiteHeaderView current="home" account={{ kind: 'signed-out' }} onSignOut={noop} />
export const ReaderOnDemo = () => <SiteHeaderView current="demo" account={{ kind: 'signed-out' }} onSignOut={noop} />
export const ReaderSignedIn = () => <SiteHeaderView current="home" account={author} onSignOut={noop} />
/** Before the browser has looked for a session: no Sign in or account buttons yet (and no space held for them), so a signed-in Author never sees "Sign in" flash. */
export const ReaderChecking = () => <SiteHeaderView account={{ kind: 'unknown' }} onSignOut={noop} />
export const Kitchen = () => <SiteHeaderView kitchen account={admin} onSignOut={noop} />
/** The Kitchen's sign-in pages: just the logo, the word "Kitchen" (not a link) and dark mode. */
export const KitchenSignIn = () => <SiteHeaderView kitchen nav={false} account={{ kind: 'signed-out' }} onSignOut={noop} />
