import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export function Kbd({
  children,
  inverted,
  className,
}: {
  children: ReactNode;
  inverted?: boolean;
  className?: string;
}) {
  return (
    <kbd
      className={cn(
        "inline-grid h-[18px] min-w-[18px] place-items-center rounded px-1 font-sans text-2xs font-medium",
        inverted ? "bg-ink-fg/15 text-ink-fg/80" : "border border-border bg-surface-2 text-fg-subtle",
        className,
      )}
    >
      {children}
    </kbd>
  );
}
