import { useAccount, type Account } from './account'
import { buttonClass, secondaryButtonClass } from './buttons'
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

// Every control in the header is exactly 40px tall, and a control that's just its icon (on a
// phone) is a 40px circle, so the bar reads as one row of equal pills.
const headerPill = 'h-10 py-0'
const iconOnPhone = `${headerPill} max-sm:w-10 max-sm:px-0`

/** A play button in a circle: the demo plays a recipe through, Level by Level. */
function PlayIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="9" />
      <path d="m10 8.5 5 3.5-5 3.5z" />
    </svg>
  )
}

/** A house: home, the list of all recipes. */
function HomeIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 11 12 4l9 7" />
      <path d="M5 10v10h14V10" />
    </svg>
  )
}

/** A person's head and shoulders, drawn in one flat line. */
function PersonIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7" />
    </svg>
  )
}

/** Top right of the header: for a signed-in Author, "Add a recipe" and their first name (which opens
 * their Kitchen); for anyone else, "Sign in". */
function AccountLink({ account }: { account: Account }) {
  // Nothing until the browser has looked, so a signed-in Author never sees "Sign in" flash.
  if (account.kind === 'unknown') return <span aria-hidden="true" className="size-10 shrink-0" />
  if (account.kind === 'signed-out') {
    return (
      // On a phone just the person, to leave room for the rest of the header.
      <Link to="/kitchen/login" aria-label="Sign in" className={`${secondaryButtonClass} ${iconOnPhone}`}>
        <PersonIcon />
        <span className="hidden sm:inline">Sign in</span>
      </Link>
    )
  }
  return (
    <>
      {/* On a phone just the plus. */}
      <Link to="/kitchen/new" aria-label="Add a recipe" className={`${secondaryButtonClass} ${iconOnPhone}`}>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
          <path d="M12 5v14M5 12h14" />
        </svg>
        <span className="hidden sm:inline">Add a recipe</span>
      </Link>
      <Link
        to="/kitchen"
        aria-label={`${account.firstName}: your Kitchen`}
      className="flex h-10 shrink-0 items-center gap-2 rounded-full border border-line-strong bg-card py-0 pr-[3px] pl-[3px] font-semibold text-ink no-underline hover:border-edge hover:text-ink sm:pr-4"
    >
      <span className="flex size-8 items-center justify-center rounded-full bg-accent-soft text-accent">
        <PersonIcon />
      </span>
      <span className="hidden sm:inline">{account.firstName}</span>
      </Link>
    </>
  )
}

/** The Reader pages' header: the logo (home), "All recipes", "Demo", dark mode and "Sign in";
 * for a signed-in Author, "Add a recipe" and their name instead of the Demo and Sign in. Every
 * item is there at every width: on a phone the wordmark gives way, not a link. */
export function SiteHeader({ current }: { current?: 'home' | 'demo' }) {
  const here = (page: 'home' | 'demo') => (current === page ? ('page' as const) : undefined)
  const account = useAccount()
  return (
    <header className="border-b border-line">
      <div className="mx-auto flex max-w-[1120px] items-center justify-between gap-3 px-3 py-[18px] min-[360px]:gap-4 min-[360px]:px-4 sm:px-6">
        <Link
          to="/"
          className="flex shrink-0 items-center gap-2.5 font-display text-heading font-bold text-ink no-underline hover:text-ink"
        >
          <Logo />
          {/* On a phone just the mark, so every link fits; the name is still read out. */}
          <span className="max-sm:sr-only">Recipes</span>
        </Link>
        <nav aria-label="Main" className="flex items-center gap-2 text-control font-medium whitespace-nowrap min-[360px]:gap-3">
          {/* A pill like the rest of the bar; on a phone just the house. Tinted on the home page. */}
          <Link
            to="/"
            aria-label="All recipes"
            aria-current={here('home')}
            className={`${secondaryButtonClass} ${iconOnPhone} aria-[current=page]:bg-seg`}
          >
            <HomeIcon />
            <span className="hidden sm:inline">All recipes</span>
          </Link>
          {/* The demo is the call to action for Readers: a filled pill, always with its word. A
              signed-in Author knows the site and never sees it. Until the browser knows who's
              here (the server's HTML), it's shown, as most visitors are Readers. */}
          {account.kind !== 'signed-in' && (
            <Link to="/demo" className={`${buttonClass} ${headerPill}`} aria-current={here('demo')}>
              <PlayIcon />
              Demo
            </Link>
          )}
          <ThemeToggle />
          {/* Filled in by the browser, never by the server: it can't know who's signed in. */}
          <span data-account className="contents">
            <AccountLink account={account} />
          </span>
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
export function AdminHeader({
  onSignOut,
  nav = true,
  admin = false,
}: {
  onSignOut?: () => void
  nav?: boolean
  /** Only the Admin looks after Categories, so only the Admin's header links to them. */
  admin?: boolean
}) {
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
              {admin && (
                <Link to="/kitchen/categories" className={navLink}>
                  Categories
                </Link>
              )}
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
