import { useEffect, useState } from 'react'
import { BASE_PATH } from './basePath'

const HEALTH_URL = `${BASE_PATH}/api/health`

// A placeholder home page: shows that the browser reaches FastAPI.
export function HelloPage() {
  const [health, setHealth] = useState('checking…')

  useEffect(() => {
    const controller = new AbortController()
    fetch(HEALTH_URL, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        const body = (await response.json()) as { status: string }
        setHealth(body.status)
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setHealth(`unreachable (${error instanceof Error ? error.message : String(error)})`)
        }
      })
    return () => controller.abort()
  }, [])

  return (
    <main className="mx-auto max-w-2xl p-6">
      <h1 className="text-3xl font-semibold">Recipes</h1>
      <p className="mt-4 text-stone-600">API health: {health}</p>
    </main>
  )
}
