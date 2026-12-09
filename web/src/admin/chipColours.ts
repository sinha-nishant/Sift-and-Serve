// References as coloured chips, one colour per kind (Review and Compare versions), with a
// darker shade of the same colour in dark mode.
export const CHIP_COLOURS: Record<string, string> = {
  ingredient: 'bg-amber-100 text-amber-950 dark:bg-amber-900/50 dark:text-amber-100',
  group: 'bg-orange-100 text-orange-950 dark:bg-orange-900/50 dark:text-orange-100',
  equipment: 'bg-sky-100 text-sky-950 dark:bg-sky-900/50 dark:text-sky-100',
  temperature: 'bg-rose-100 text-rose-950 dark:bg-rose-900/50 dark:text-rose-100',
  duration: 'bg-violet-100 text-violet-950 dark:bg-violet-900/50 dark:text-violet-100',
  scaled_amount: 'bg-emerald-100 text-emerald-950 dark:bg-emerald-900/50 dark:text-emerald-100',
  fixed_amount: 'bg-line-strong text-ink',
  size: 'bg-teal-100 text-teal-950 dark:bg-teal-900/50 dark:text-teal-100',
}
