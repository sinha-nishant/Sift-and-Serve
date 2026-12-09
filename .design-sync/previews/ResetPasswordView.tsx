import { ResetPasswordView } from 'recipes-web'
import { noop } from '../samples'

const props = { error: '', busy: false, code: '', password: '', onCodeChange: noop, onPasswordChange: noop, onVerify: noop, onSavePassword: noop }
export const Code = () => <ResetPasswordView {...props} step="verify" />
export const NewPassword = () => <ResetPasswordView {...props} step="new-password" />
export const Expired = () => <ResetPasswordView {...props} step="expired" />
