// What a demo run turns a pasted recipe into, drawn in the site's own styles: the pasted text on
// the left, the recipe it becomes on the right (a Level picked, a step with the ingredients it
// uses above it, a beginner's tip, and the check the editor runs). A picture, so it's hidden from
// screen readers apart from its caption.

const pasted = `Fudgy brownies

170g butter
250g sugar
2 eggs
65g cocoa
95g flour

Melt the butter, then stir in the sugar.
Beat in the eggs one at a time. Fold in
the cocoa and flour. Bake at 175C for
25 min.`

export function BeforeAfter() {
  return (
    <figure data-tour="demo-before-after" className="flex flex-col gap-3">
      <div aria-hidden="true" className="grid gap-4 rounded-card border border-line bg-card p-4 sm:grid-cols-[1fr_auto_1.3fr] sm:items-center sm:p-6">
        <div className="flex flex-col gap-2">
          <span className="text-fine font-semibold tracking-wide text-faint uppercase">Before: what you paste</span>
          <pre className="m-0 rounded-field border border-line bg-page p-3 font-mono text-fine leading-relaxed whitespace-pre-wrap text-muted">
            {pasted}
          </pre>
        </div>
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" className="mx-auto rotate-90 stroke-accent sm:rotate-0" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M5 12h14M13 6l6 6-6 6" />
        </svg>
        <div className="flex flex-col gap-2">
          <span className="text-fine font-semibold tracking-wide text-faint uppercase">After: the recipe it becomes</span>
          <div className="flex flex-col gap-3 rounded-field border border-line bg-page p-3">
            <div className="flex gap-1 rounded-field bg-seg p-1 text-fine">
              <span className="flex-1 rounded-field bg-card py-1.5 text-center font-semibold text-ink shadow-sm">Beginner</span>
              <span className="flex-1 py-1.5 text-center text-muted">Hobbyist</span>
              <span className="flex-1 py-1.5 text-center text-muted">Expert</span>
            </div>
            <div className="flex gap-3">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-full border-[1.5px] border-edge bg-card font-display text-fine font-bold">1</span>
              <div className="flex flex-col gap-1.5 text-small">
                <div className="flex flex-wrap gap-1.5 text-fine">
                  <span className="rounded-full border border-tile-line bg-tile px-2.5 py-0.5"><b>170 g</b> butter</span>
                  <span className="rounded-full border border-tile-line bg-tile px-2.5 py-0.5"><b>250 g</b> sugar</span>
                </div>
                <p className="m-0 leading-snug">
                  Melt the butter over low heat until just liquid, about <b>3 minutes</b>, then stir in the sugar.
                </p>
                <p className="m-0 rounded-field bg-tip px-2.5 py-1.5 text-fine text-tip-ink">
                  Tip: take it off the heat before it bubbles, or the brownies turn greasy.
                </p>
              </div>
            </div>
            <p className="m-0 rounded-field bg-warn-soft px-2.5 py-1.5 text-fine text-warn">
              Check: “175C” has no pan size. Add one so the bake time holds.
            </p>
          </div>
        </div>
      </div>
      <figcaption className="max-w-2xl text-body text-muted">
        Before and after: a pasted recipe becomes steps that list the ingredients they use, with
        amounts, right above each step. Pick Beginner for tips at every step or Expert for the short
        version, and the editor flags anything missing, like a pan size.
      </figcaption>
    </figure>
  )
}
