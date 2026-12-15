import { cn } from "@/lib/cn";

/** The Veridex mark: a "V" whose right stroke completes a check — every answer is verified. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={cn("size-6", className)} aria-hidden>
      <rect width="24" height="24" rx="6.5" className="fill-ink" />
      <path
        d="M6.5 8.25 10.4 16a.6.6 0 0 0 1.07 0L17.75 5.5"
        fill="none"
        className="stroke-ink-fg"
        strokeWidth="2.1"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <LogoMark />
      <span className="text-[15px] font-semibold tracking-[-0.02em] text-fg">Veridex</span>
    </span>
  );
}
