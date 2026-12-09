import { Navigate, useLocation } from 'react-router'
import { HomePage } from './reader/HomePage'

// The Reader's home page (reader/HomePage). Supabase sends a password-reset link to the Site
// URL (`/recipes`) when the reset page isn't on its list of redirect URLs; pass its tokens (or
// its error) on to the reset page.
export function Home() {
  const { hash } = useLocation()
  const params = new URLSearchParams(hash.slice(1))
  if (params.get('type') === 'recovery' || params.has('error_code')) {
    return <Navigate to={{ pathname: '/kitchen/reset-password', hash }} replace />
  }
  return <HomePage />
}
