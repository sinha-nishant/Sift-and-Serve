// Stands for a "Time" label (the recipe overview, the home cards); say "Time" for screen readers.
export function ClockIcon({ className = 'size-3.5 sm:size-[18px]' }: { className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      fill="none"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`shrink-0 stroke-accent ${className}`}
    >
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </svg>
  )
}
