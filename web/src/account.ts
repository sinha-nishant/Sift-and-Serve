import { useEffect, useState } from 'react'

// Who's signed in, as the Reader pages' header shows it: an Author (first name, email, and whether
// they're the Admin), or nobody. A Reader without a Supabase session never loads supabase-js: the
// header only looks for the session's key in localStorage, and loads the client and asks FastAPI
// (`/kitchen/me`) only when one is there. The answer is kept for the browser tab so other pages
// don't ask again.

export type Account =
  | { kind: 'unknown' }
  | { kind: 'signed-out' }
  | { kind: 'signed-in'; firstName: string; email: string | null; isAdmin: boolean }

type Me = Omit<Extract<Account, { kind: 'signed-in' }>, 'kind'>

const ME_KEY = 'recipes.me'

/** Sent on `window` once this tab has signed out, so whatever showed a signed-in Author (the
 * header, a recipe's Edit) goes back to how a Reader sees it. */
export const SIGNED_OUT_EVENT = 'recipes:signed-out'

/** Ends the Supabase session (in every tab: an open Kitchen goes to sign-in) and tells this tab. */
export async function signOut(): Promise<void> {
  const { getSupabase } = await import('./admin/supabase')
  const supabase = await getSupabase()
  await supabase.auth.signOut()
  forget()
  window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
}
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

async function loadMe(): Promise<Me | null> {
  const [{ getSupabase }, { adminFetch }] = await Promise.all([import('./admin/supabase'), import('./admin/adminApi')])
  const supabase = await getSupabase()
  const response = await adminFetch(supabase, '/me')
  if (!response.ok) return null
  const me = (await response.json()) as { byline?: string; email?: string | null; is_admin?: boolean }
  const name = firstName(me.byline ?? '')
  return name ? { firstName: name, email: me.email ?? null, isAdmin: me.is_admin === true } : null
}

// Who's signed in, kept for this tab; storage can be blocked, and then it's just asked for again.
function remembered(): Me | null {
  try {
    const kept = JSON.parse(sessionStorage.getItem(ME_KEY) ?? 'null') as Partial<Me> | null
    if (!kept || typeof kept.firstName !== 'string' || !kept.firstName) return null
    return { firstName: kept.firstName, email: kept.email ?? null, isAdmin: kept.isAdmin === true }
  } catch {
    return null
  }
}
function remember(me: Me) {
  try {
    sessionStorage.setItem(ME_KEY, JSON.stringify(me))
  } catch {
    // Not kept: asked for again on the next page.
  }
}
function forget() {
  try {
    sessionStorage.removeItem(ME_KEY)
  } catch {
    // Nothing kept.
  }
}

/** Who's signed in on this browser; after signOut, nobody. */
export function useAccount(): Account {
  // Unknown until the browser has looked, so the server's HTML and the first render agree.
  const [account, setAccount] = useState<Account>({ kind: 'unknown' })

  useEffect(() => {
    const signedOut = () => setAccount({ kind: 'signed-out' })
    window.addEventListener(SIGNED_OUT_EVENT, signedOut)
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signedOut)
  }, [])

  useEffect(() => {
    let cancelled = false
    if (!hasAuthorSession()) {
      forget()
      setAccount({ kind: 'signed-out' })
      return
    }
    const known = remembered()
    if (known) {
      setAccount({ kind: 'signed-in', ...known })
      return
    }
    loadMe()
      .then((me) => {
        if (cancelled) return
        if (me) remember(me)
        setAccount(me ? { kind: 'signed-in', ...me } : { kind: 'signed-out' })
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
