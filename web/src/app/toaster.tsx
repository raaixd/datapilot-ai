import { Toaster } from "sonner";

import { useTheme } from "@/lib/theme";

export function ThemedToaster() {
  const { resolved } = useTheme();
  return (
    <Toaster
      theme={resolved}
      position="bottom-right"
      gap={8}
      toastOptions={{
        classNames: {
          toast:
            "!rounded-xl !border !border-border !bg-surface !text-fg !shadow-lg !font-sans !text-[13px] !gap-2.5",
          description: "!text-fg-muted",
          success: "[&_[data-icon]]:!text-good",
          error: "[&_[data-icon]]:!text-critical",
        },
      }}
    />
  );
}
