import { buttonClass } from './buttons'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { setTheme, useTheme } from './theme'
import { Tour } from './tour/Tour'

// The header and footer every page shares (Claude Design, "Recipe website design"): the logo,
// the page's links and the dark-mode switch; the Admin area's header adds an "Admin" badge.

/** The site's mark: a bowl with steam, on the accent green. */
export function Logo({ small = false }: { small?: boolean }) {
  // Sizes as classes, not an inline style: the server writes a style differently from the browser.
  return (
    <span
      aria-hidden="true"
      className={`flex shrink-0 items-center justify-center bg-accent ${small ? 'size-[30px] rounded-field' : 'size-8 rounded-field'}`}
    >
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        className="stroke-on-accent"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M4 13h16a8 8 0 0 1-16 0Z" />
        <path d="M8 9c0-2 1.5-2 1.5-4M12 9c0-2 1.5-2 1.5-4M16 9c0-2 1.5-2 1.5-4" />
      </svg>
    </span>
  )
}

/** The moon button: dark mode on or off, remembered on this browser. */
export function ThemeToggle({ small = false }: { small?: boolean }) {
  const dark = useTheme() === 'dark'
  return (
    <button
      type="button"
      aria-label="Dark mode"
      aria-pressed={dark}
      onClick={() => setTheme(dark ? 'light' : 'dark')}
      className={`flex shrink-0 cursor-pointer items-center justify-center rounded-full border border-line-strong bg-card p-0 text-ink hover:bg-seg ${small ? 'size-9' : 'size-10'}`}
    >
      {dark ? (
        <svg
          aria-hidden="true"
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
        >
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </svg>
      ) : (
        <svg
          aria-hidden="true"
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
        </svg>
      )}
    </button>
  )
}

const navLink = 'text-muted no-underline hover:text-ink aria-[current=page]:text-ink'

/** The Reader pages' header: the logo (home), "All recipes", "Try the demo" and dark mode. */
export function SiteHeader({ current }: { current?: 'home' | 'demo' }) {
  const here = (page: 'home' | 'demo') => (current === page ? ('page' as const) : undefined)
  return (
    <header className="border-b border-line">
      <div className="mx-auto flex max-w-[1120px] items-center justify-between gap-4 px-4 py-[18px] sm:px-6">
        <Link
          to="/"
          className="flex shrink-0 items-center gap-2.5 font-display text-heading font-bold text-ink no-underline hover:text-ink"
        >
          <Logo />
          Recipes
        </Link>
        <nav aria-label="Main" className="flex items-center gap-5 text-control font-medium sm:gap-7">
          {/* On a phone the logo is the way home, leaving room for the demo. */}
          <Link to="/" className={`hidden sm:inline ${navLink}`} aria-current={here('home')}>
            All recipes
          </Link>
          {/* The demo is the call to action: a filled pill, not a plain link. */}
          <Link to="/demo" className={`${buttonClass} min-h-11 sm:min-h-10`} aria-current={here('demo')}>
            Try the demo
          </Link>
          <ThemeToggle />
        </nav>
      </div>
      <Tour />
    </header>
  )
}

/** The Reader pages' footer. */
export function SiteFooter({ link }: { link: ReactNode }) {
  return (
    <footer className="border-t border-line">
      <div className="mx-auto flex max-w-[1120px] flex-wrap justify-between gap-4 px-6 py-7 text-small text-faint">
        <span>Made at home, tested in a home oven.</span>
        {link}
      </div>
    </footer>
  )
}

export const footerLinkClass = 'text-muted no-underline hover:text-ink'

/** The Kitchen's header: the logo with a "Kitchen" badge, its links and the dark-mode switch. */
// nav off on the sign-in pages, where its links would only lead back to sign-in.
export function AdminHeader({ onSignOut, nav = true }: { onSignOut?: () => void; nav?: boolean }) {
  return (
    <header className="border-b border-line">
      <div className="mx-auto flex max-w-[1184px] flex-wrap items-center justify-between gap-4 px-6 py-4">
        <div className="flex items-center gap-3">
          <Link
            to="/kitchen"
            className="flex items-center gap-2.5 font-display text-logo font-bold text-ink no-underline hover:text-ink"
          >
            <Logo small />
            Recipes
          </Link>
          <Badge>Kitchen</Badge>
        </div>
        <nav aria-label="Kitchen" className="flex items-center gap-6 text-sm font-medium">
          {nav && (
            <>
              <Link to="/kitchen" className={navLink}>
                All recipes
              </Link>
              <Link to="/kitchen/categories" className={navLink}>
                Categories
              </Link>
            </>
          )}
          {onSignOut && (
            <button type="button" onClick={onSignOut} className={`cursor-pointer ${navLink}`}>
              Sign out
            </button>
          )}
          <ThemeToggle small />
        </nav>
      </div>
    </header>
  )
}

const BADGE_TONES = {
  plain: 'bg-seg text-muted',
  accent: 'bg-accent-soft text-accent',
  tip: 'bg-tip text-tip-ink',
  warn: 'bg-warn-soft text-warn',
} as const

/** A small rounded label: "Admin", "Draft", "Published", "New category". */
export function Badge({
  tone = 'plain',
  children,
}: {
  tone?: keyof typeof BADGE_TONES
  children: ReactNode
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${BADGE_TONES[tone]}`}
    >
      {children}
    </span>
  )
}
