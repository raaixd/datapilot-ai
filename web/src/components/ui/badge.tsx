import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

type Tone = "neutral" | "good" | "warning" | "critical" | "info";

const tones: Record<Tone, string> = {
  neutral: "bg-surface-2 text-fg-muted border-border",
  good: "bg-good-bg text-good border-transparent",
  warning: "bg-warning-bg text-warning border-transparent",
  critical: "bg-critical-bg text-critical border-transparent",
  info: "bg-info-bg text-info border-transparent",
};

export function Badge({
  tone = "neutral",
  children,
  className,
  icon,
}: {
  tone?: Tone;
  children: ReactNode;
  className?: string;
  icon?: ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-md border px-1.5 text-2xs font-medium whitespace-nowrap [&_svg]:size-3",
        tones[tone],
        className,
      )}
    >
      {icon}
      {children}
    </span>
  );
}

export function StatusDot({ tone = "neutral", pulse }: { tone?: Tone; pulse?: boolean }) {
  const color = {
    neutral: "bg-fg-subtle",
    good: "bg-good",
    warning: "bg-warning",
    critical: "bg-critical",
    info: "bg-info",
  }[tone];
  return (
    <span className="relative inline-flex size-1.5 shrink-0">
      {pulse ? <span className={cn("absolute inset-0 animate-ping rounded-full opacity-60", color)} /> : null}
      <span className={cn("relative size-1.5 rounded-full", color)} />
    </span>
  );
}
