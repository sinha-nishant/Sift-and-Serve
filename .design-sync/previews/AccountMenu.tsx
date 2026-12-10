import { AccountMenu } from 'recipes-web'
import { noop } from '../samples'

// Closed: its items (Your Kitchen, Categories and Authors for the Admin, Sign out) open on a
// click, and Headless UI's Menu offers no open state from outside the component.
export const Author = () => (
  <AccountMenu account={{ kind: 'signed-in', firstName: 'Ana', email: 'ana@example.com', isAdmin: false }} onSignOut={noop} />
)
export const Admin = () => (
  <AccountMenu account={{ kind: 'signed-in', firstName: 'Sam', email: 'admin@example.com', isAdmin: true }} onSignOut={noop} />
)
