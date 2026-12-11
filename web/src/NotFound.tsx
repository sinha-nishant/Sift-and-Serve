import { Link } from 'react-router'

export function NotFound() {
  return (
    <main className="mx-auto max-w-2xl p-6">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <Link to="/" className="mt-4 inline-block underline">
        Sift &amp; Serve home
      </Link>
    </main>
  )
}
