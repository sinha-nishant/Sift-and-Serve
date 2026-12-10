import { useEffect, useState } from 'react'

// Who's signed in, as the Reader pages' header shows it: an Author's first name, or nobody. A
// Reader without a Supabase session never loads supabase-js: the header only looks for the
// session's key in localStorage, and loads the client and asks FastAPI (`/kitchen/me`) only when
// one is there. The name is kept for the browser tab so other pages don't ask again.

export type Account = { kind: 'unknown' } | { kind: 'signed-out' } | { kind: 'signed-in'; firstName: string }

const NAME_KEY = 'recipes.first-name'

/** Whether this browser holds a Supabase Auth session: supabase-js keeps it in localStorage as
 * `sb-<project>-auth-token` (admin/supabase.ts). Read without supabase-js; the Kitchen checks
 * the session itself before anything is edited. */
export function hasAuthorSession(storage: Storage | undefined = globalThis.localStorage): boolean {
  try {
    if (!storage) return false
    for (let i = 0; i < storage.length; i++) {
      if (/^sb-.+-auth-token$/.test(storage.key(i) ?? '')) return true
    }
  } catch {
    // Storage blocked (private mode, say): not signed in here.
  }
  return false
}

/** The first word of an Author's byline: "Nishant Sinha" → "Nishant". */
export function firstName(byline: string): string {
  return byline.trim().split(/\s+/)[0] ?? ''
}

async function loadFirstName(): Promise<string | null> {
  const [{ getSupabase }, { adminFetch }] = await Promise.all([import('./admin/supabase'), import('./admin/adminApi')])
  const supabase = await getSupabase()
  const response = await adminFetch(supabase, '/me')
  if (!response.ok) return null
  const me = (await response.json()) as { byline?: string }
  return firstName(me.byline ?? '') || null
}

// The name kept for this tab; storage can be blocked, and then it's just asked for again.
function remembered(): string | null {
  try {
    return sessionStorage.getItem(NAME_KEY)
  } catch {
    return null
  }
}
function remember(name: string) {
  try {
    sessionStorage.setItem(NAME_KEY, name)
  } catch {
    // Not kept: asked for again on the next page.
  }
}
function forget() {
  try {
    sessionStorage.removeItem(NAME_KEY)
  } catch {
    // Nothing kept.
  }
}

export function useAccount(): Account {
  // Unknown until the browser has looked, so the server's HTML and the first render agree.
  const [account, setAccount] = useState<Account>({ kind: 'unknown' })

  useEffect(() => {
    let cancelled = false
    if (!hasAuthorSession()) {
      forget()
      setAccount({ kind: 'signed-out' })
      return
    }
    const known = remembered()
    if (known) {
      setAccount({ kind: 'signed-in', firstName: known })
      return
    }
    loadFirstName()
      .then((name) => {
        if (cancelled) return
        if (name) remember(name)
        setAccount(name ? { kind: 'signed-in', firstName: name } : { kind: 'signed-out' })
      })
      .catch(() => {
        if (!cancelled) setAccount({ kind: 'signed-out' })
      })
    return () => {
      cancelled = true
    }
  }, [])

  return account
}
