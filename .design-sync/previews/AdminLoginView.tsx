import { AdminLoginView } from 'recipes-web'
import { noop } from '../samples'

const props = {
  error: '', busy: false, email: '', password: '', code: '', needsCaptcha: false,
  onEmailChange: noop, onPasswordChange: noop, onCodeChange: noop, onSignIn: noop, onVerify: noop,
  onStartEnrolment: noop, onFinishEnrolment: noop, onStartOver: noop, onForgot: noop,
  onBackToSignIn: noop, onSendResetEmail: noop,
}
export const Password = () => <AdminLoginView {...props} step="password" email="author@example.com" />
export const Code = () => <AdminLoginView {...props} step="verify" code="123" />
export const WrongPassword = () => <AdminLoginView {...props} step="password" email="author@example.com" error="Invalid login credentials" />
export const Forgot = () => <AdminLoginView {...props} step="forgot" email="author@example.com" />
