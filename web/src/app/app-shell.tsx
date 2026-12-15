import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Menu } from "lucide-react";
import { Suspense, useEffect, useMemo, useState } from "react";
import { Outlet, useLocation } from "react-router";

import { LogoMark } from "@/components/logo";
import { Spinner } from "@/components/ui/spinner";
import { CreateProjectDialog } from "@/features/projects/create-project-dialog";

import { AppActionsContext } from "./app-actions";
import { CommandPalette } from "./command-palette";
import { Sidebar } from "./sidebar";

export function AppShell() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const location = useLocation();

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const actions = useMemo(
    () => ({ openPalette: () => setPaletteOpen(true), openNewProject: () => setNewProjectOpen(true) }),
    [],
  );

  const sidebar = (onNavigate?: () => void) => (
    <Sidebar
      onOpenPalette={() => {
        onNavigate?.();
        setPaletteOpen(true);
      }}
      onNewProject={() => {
        onNavigate?.();
        setNewProjectOpen(true);
      }}
      onNavigate={onNavigate}
    />
  );

  return (
    <AppActionsContext.Provider value={actions}>
      <div className="flex h-dvh overflow-hidden bg-bg">
        <aside className="hidden w-60 shrink-0 lg:block">{sidebar()}</aside>

        <DialogPrimitive.Root open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
          <DialogPrimitive.Portal>
            <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-black/30 data-[state=open]:animate-fade-in lg:hidden" />
            <DialogPrimitive.Content
              aria-describedby={undefined}
              className="fixed inset-y-0 left-0 z-50 w-64 border-r border-border bg-bg shadow-lg outline-none lg:hidden"
            >
              <DialogPrimitive.Title className="sr-only">Navigation</DialogPrimitive.Title>
              {sidebar(() => setMobileNavOpen(false))}
            </DialogPrimitive.Content>
          </DialogPrimitive.Portal>
        </DialogPrimitive.Root>

        <div className="flex min-w-0 flex-1 flex-col lg:py-2 lg:pr-2">
          <div className="flex h-12 shrink-0 items-center gap-3 border-b border-border px-4 lg:hidden">
            <button
              type="button"
              aria-label="Open navigation"
              onClick={() => setMobileNavOpen(true)}
              className="grid size-8 cursor-pointer place-items-center rounded-lg text-fg-muted hover:bg-surface-2"
            >
              <Menu className="size-4" />
            </button>
            <LogoMark className="size-5" />
            <span className="text-sm font-semibold tracking-[-0.02em]">Veridex</span>
          </div>
          <main
            key={location.pathname.split("/").slice(0, 3).join("/")}
            className="relative min-h-0 flex-1 overflow-y-auto bg-surface lg:rounded-xl lg:border lg:border-border lg:shadow-sm"
          >
            <Suspense
              fallback={
                <div className="grid h-full place-items-center">
                  <Spinner className="text-fg-subtle" />
                </div>
              }
            >
              <Outlet />
            </Suspense>
          </main>
        </div>
      </div>

      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
        onNewProject={() => setNewProjectOpen(true)}
      />
      <CreateProjectDialog open={newProjectOpen} onOpenChange={setNewProjectOpen} />
    </AppActionsContext.Provider>
  );
}
