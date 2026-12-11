import { Logo } from '../SiteChrome'

/**
 * The picture a link to the home, demo or join page shows in a chat app, Slack or a social site
 * (its `og:image`); each page's words are in shareCards.ts: the logo and the page's headline on the logo's butter yellow, 1200×630.
 * `npm run share-cards` saves each page's card as public/share/<page>.png, which the server's
 * tags point to (api share.py, PAGES). It keeps the light palette in dark mode too.
 */
export function ShareCard({ headline, line }: { headline: string; line: string }) {
  return (
    <div
      data-share-card
      className="light flex h-[630px] w-[1200px] shrink-0 items-center gap-[72px] bg-hl px-[84px] font-display text-ink"
    >
      <Logo className="size-[288px]" />
      <div className="flex min-w-0 flex-col gap-6">
        <p className="m-0 text-[76px] leading-[1.05] font-bold tracking-[-0.02em] text-balance">{headline}</p>
        <p className="m-0 text-[34px] leading-[1.3] text-balance text-muted">{line}</p>
        <p className="m-0 mt-4 text-[26px] font-semibold text-accent-hover">Sift &amp; Serve · sinhanishant.com/recipes</p>
      </div>
    </div>
  )
}
