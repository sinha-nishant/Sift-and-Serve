import { signOut, useAccount, type Account } from './account'
import { buttonClass, secondaryButtonClass } from './buttons'
import { Menu, MenuButton, MenuItem, MenuItems, MenuSeparator } from '@headlessui/react'
import type { ReactNode } from 'react'
import { Link, NavLink, useNavigate } from 'react-router'
import { setTheme, useTheme } from './theme'
import { Tour } from './tour/Tour'

// The header and footer every page shares (Claude Design, "Recipe website design"): the logo,
// the page's links and the dark-mode switch. The Kitchen shares it and adds a filled "Kitchen" link.

// Where the sugar lands on the brownie's top, and where it is still falling.
const SUGAR_ON_TOP = [
  [22.5, 37.4], [27.2, 39.3], [32, 41.1], [27.2, 35.6], [32, 37.4],
  [36.8, 39.3], [32, 33.7], [36.8, 35.6], [41.5, 37.4],
]
const SUGAR_FALLING = [[29, 20], [35, 22], [31, 26]]

/**
 * The site's mark (Claude Design, "Sift & Serve icon"): a sieve dusting sugar onto a brownie,
 * drawn in 3D line on the highlight colour (butter yellow; a deep gold in dark mode), which the
 * header shares.
 */
export function Logo({ small = false, className }: { small?: boolean; className?: string }) {
  // Sizes as classes, not an inline style: the server writes a style differently from the browser.
  // `className` sizes it otherwise (the share card's is 288px).
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 64 64"
      className={`shrink-0 ${className ?? (small ? 'size-[30px]' : 'size-[53px]')}`}
    >
      <rect width="64" height="64" rx="20" className="fill-hl" />
      <g transform="translate(32 32) scale(1.15) translate(-33 -30.3)" stroke="#141726" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round">
        <path d="M13 37.4L32 44.8V54.8L13 47.4Z" fill="#4a2a1b" />
        <path d="M32 44.8L51 37.4V47.4L32 54.8Z" fill="#5d3522" />
        <path d="M32 30L51 37.4L32 44.8L13 37.4Z" fill="#7a4a30" />
        <path d="M32 30L51 37.4L32 44.8L13 37.4Z" fill="#fff" opacity=".35" stroke="none" />
        {SUGAR_ON_TOP.map(([x, y]) => (
          <circle key={`${x},${y}`} cx={x} cy={y} r="0.86" fill="#fff" stroke="none" />
        ))}
        <path d="M22 8a10 8 0 0 0 20 0Z" fill="#dfe5f5" />
        <rect x="41" y="6.8" width="12" height="2.4" rx="1.2" fill="#dfe5f5" />
        <ellipse cx="32" cy="8" rx="10" ry="2.6" fill="#1f2e58" />
        {SUGAR_FALLING.map(([x, y]) => (
          <circle key={`${x},${y}`} cx={x} cy={y} r="1.2" fill="#fff" strokeWidth="0.7" />
        ))}
      </g>
    </svg>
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

/** A price tag: the Categories. */
function TagIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 12V4h8l10 10-8 8z" />
      <circle cx="7.5" cy="8.5" r="1.5" />
    </svg>
  )
}

/** Two people: the Authors. */
function PeopleIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="9" cy="8" r="3.5" />
      <path d="M2 20c0-3.5 3-6 7-6s7 2.5 7 6" />
      <path d="M16 4.5a3.5 3.5 0 0 1 0 7M19 14.5c1.8.9 3 2.8 3 5.5" />
    </svg>
  )
}

/** A door with an arrow leaving it. */
function SignOutIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M15 4h4v16h-4" />
      <path d="M10 8l-4 4 4 4M6 12h10" />
    </svg>
  )
}

const menuItem =
  'flex w-full cursor-pointer items-center gap-2.5 rounded-field border-0 bg-transparent px-3 py-2.5 text-left text-control font-medium text-ink no-underline hover:bg-seg hover:text-ink data-focus:bg-seg data-focus:text-ink'

type SignedIn = Extract<Account, { kind: 'signed-in' }>

/** The signed-in Author's name, which opens their menu: Your Kitchen (and, for the Admin,
 * Categories and Authors), Sign out, and the email they're signed in with. Headless UI's Menu
 * does the rest: arrow keys, Escape, a click elsewhere, focus back on the name. */
export function AccountMenu({ account, onSignOut }: { account: SignedIn; onSignOut: () => void }) {
  return (
    <Menu>
      <MenuButton
        aria-label={`${account.firstName}: account menu`}
        className="flex h-10 shrink-0 cursor-pointer items-center gap-2 rounded-full border border-line-strong bg-card py-0 pr-[3px] pl-[3px] font-semibold text-ink hover:border-edge data-open:border-accent data-open:ring-3 data-open:ring-accent-soft sm:pr-4"
      >
        <span className="flex size-8 items-center justify-center rounded-full bg-accent-soft text-accent">
          <PersonIcon />
        </span>
        <span className="hidden sm:inline">{account.firstName}</span>
      </MenuButton>
      <MenuItems
        anchor={{ to: 'bottom end', gap: 8 }}
        className="z-20 w-60 rounded-card border border-line-strong bg-card p-1.5 whitespace-normal shadow-lg focus:outline-none"
      >
        <MenuItem as={Link} to="/kitchen" className={menuItem}>
          <Logo small />
          Your Kitchen
        </MenuItem>
        {account.isAdmin && (
          <>
            <MenuItem as={Link} to="/kitchen/categories" className={menuItem}>
              <TagIcon />
              Categories
            </MenuItem>
            <MenuItem as={Link} to="/kitchen/authors" className={menuItem}>
              <PeopleIcon />
              Authors
            </MenuItem>
          </>
        )}
        <MenuSeparator className="my-1 border-t border-line" />
        <MenuItem as="button" type="button" onClick={onSignOut} className={menuItem}>
          <SignOutIcon />
          Sign out
        </MenuItem>
        <p className="m-0 px-3 pt-1 pb-1.5 text-small break-words text-muted">
          {`Signed in as ${account.email ?? account.firstName}${account.isAdmin ? ' · Admin' : ''}`}
        </p>
      </MenuItems>
    </Menu>
  )
}

/** Top right of the header: for a signed-in Author, "Add a Recipe" and their name (which opens
 * their menu); for anyone else, "Sign in". */
function AccountLink({ account, onSignOut }: { account: Account; onSignOut: () => void }) {
  // Nothing until the browser has looked, so a signed-in Author never sees "Sign in" flash, and
  // no empty space held for it either: the buttons simply appear a moment later.
  if (account.kind === 'unknown') return null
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
      <Link to="/kitchen/new" aria-label="Add a Recipe" className={`${secondaryButtonClass} ${iconOnPhone}`}>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
          <path d="M12 5v14M5 12h14" />
        </svg>
        <span className="hidden sm:inline">Add a Recipe</span>
      </Link>
      <AccountMenu account={account} onSignOut={onSignOut} />
    </>
  )
}

/** Every page's header: the logo (home), "All recipes", "Demo", dark mode and "Sign in"; for a
 * signed-in Author, "Add a Recipe" and their name (with its menu) instead of the Demo and Sign in.
 * Every item is there at every width: on a phone the wordmark gives way, not a link. The Kitchen's
 * pages add a filled "Kitchen" link; its sign-in pages (`nav` off) show the logo, the word "Kitchen" (not a link) and dark mode. */
export function SiteHeader({
  current,
  kitchen = false,
  nav = true,
}: {
  current?: 'home' | 'demo'
  kitchen?: boolean
  nav?: boolean
}) {
  const account = useAccount()
  const navigate = useNavigate()
  // A Reader page stays where it is, now signed out. The Kitchen has nothing left to show, so it
  // goes to All Recipes first: leaving before the session ends keeps the Kitchen from sending
  // this tab to its sign-in page on the way.
  const onSignOut = () => {
    if (kitchen) navigate('/', { replace: true })
    void signOut()
  }
  return (
    <SiteHeaderView
      current={current}
      kitchen={kitchen}
      nav={nav}
      account={account}
      onSignOut={onSignOut}
      tour={<Tour />}
    />
  )
}

export type SiteHeaderViewProps = {
  current?: 'home' | 'demo'
  kitchen?: boolean
  nav?: boolean
  /** Who's signed in (useAccount). */
  account: Account
  onSignOut: () => void
  /** Under a Reader page's header: the tour's offer or the tour itself. */
  tour?: ReactNode
}

/** SiteHeader drawn only from its props: the account is passed in rather than read. */
export function SiteHeaderView({
  current,
  kitchen = false,
  nav = true,
  account,
  onSignOut,
  tour,
}: SiteHeaderViewProps) {
  const here = (page: 'home' | 'demo') => (current === page ? ('page' as const) : undefined)
  return (
    <>
    <header className="light border-b border-line bg-hl">
      <div
        className={`mx-auto flex items-center justify-between gap-3 px-3 py-2 min-[360px]:gap-4 min-[360px]:px-4 sm:px-6 ${kitchen ? 'max-w-[1184px]' : 'max-w-[1120px]'}`}
      >
        <span className="flex shrink-0 items-center gap-3">
          <Link
            to="/"
            className="flex shrink-0 items-center gap-2.5 font-display text-heading font-bold text-ink no-underline hover:text-ink"
          >
            <Logo />
            {/* On a phone just the mark, so every link fits; the name is still read out. */}
            <span className="text-[1.2em] max-sm:sr-only">Sift &amp; Serve</span>
          </Link>
          {/* Says you're in the Kitchen, filled like the Readers' Demo pill, and takes you to its
              home; on a phone the old badge's size, so the bar still fits at 375px. On the sign-in pages
              (`nav` off) just the word: a link there would only lead back to sign-in. */}
          {kitchen &&
            (nav ? (
              <NavLink to="/kitchen" end className={`${buttonClass} ${headerPill} max-sm:px-2.5 max-sm:text-xs`}>
                Kitchen
              </NavLink>
            ) : (
              <span className="text-control font-semibold text-ink">Kitchen</span>
            ))}
        </span>
        {!nav ? (
          <ThemeToggle />
        ) : (
        <nav aria-label="Main" className="flex items-center gap-2 text-control font-medium whitespace-nowrap min-[360px]:gap-3">
          {/* The demo is the call to action for Readers: a filled pill, always with its word. A
              signed-in Author knows the site and never sees it. Until the browser knows who's
              here (the server's HTML), it's shown, as most visitors are Readers. */}
          {account.kind !== 'signed-in' && !kitchen && (
            <Link to="/demo" className={`${buttonClass} ${headerPill}`} aria-current={here('demo')}>
              <PlayIcon />
              Demo
            </Link>
          )}
          {/* A pill like the rest of the bar; on a phone just the house. */}
          <Link
            to="/"
            aria-label="All Recipes"
            aria-current={here('home')}
            className={`${secondaryButtonClass} ${iconOnPhone}`}
          >
            <HomeIcon />
            <span className="hidden sm:inline">All Recipes</span>
          </Link>
          {/* Filled in by the browser, never by the server: it can't know who's signed in. */}
          <span data-account className="contents">
            <AccountLink account={account} onSignOut={onSignOut} />
          </span>
          <ThemeToggle />
        </nav>
        )}
      </div>
    </header>
    {/* Outside the header, so the Tour's cards follow dark mode rather than the header's light. */}
    {!kitchen && tour}
    </>
  )
}

/** The Reader pages' footer. */
export function SiteFooter({ link }: { link: ReactNode }) {
  return (
    <footer className="border-t border-line">
      <div className="mx-auto flex max-w-[1120px] flex-wrap justify-between gap-4 px-6 py-7 text-small text-faint">
        <span>
          Made at home, tested in a home oven. Made by{' '}
          <a
            href="https://www.linkedin.com/in/sinha-nishant/"
            target="_blank"
            rel="noreferrer"
            className="text-muted underline underline-offset-2 hover:text-ink"
          >
            Nishant Sinha
          </a>
          .
        </span>
        <span className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <a
            href="https://github.com/sinha-nishant/Sift-and-Serve"
            target="_blank"
            rel="noreferrer"
            className={`inline-flex items-center gap-1.5 ${footerLinkClass}`}
          >
            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
              <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8z" />
            </svg>
            Source on GitHub
          </a>
          {link}
        </span>
      </div>
    </footer>
  )
}

export const footerLinkClass = 'text-muted no-underline hover:text-ink'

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
