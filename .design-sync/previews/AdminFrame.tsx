import { AdminFrame, ErrorText, buttonClass } from 'recipes-web'

export const Narrow = () => (
  <AdminFrame title="Sign in">
    <p>Email and password, then the code from your authenticator app.</p>
    <button className={buttonClass}>Sign in</button>
  </AdminFrame>
)
export const Wide = () => (
  <AdminFrame title="Categories" wide>
    <p>Every Category, where the Author renames one.</p>
    <ErrorText error="Couldn't load the Categories." />
  </AdminFrame>
)
