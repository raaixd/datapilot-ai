import { Command } from "cmdk";
import { Activity, FolderOpen, Home, Monitor, Moon, Plus, Sun, Table2 } from "lucide-react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import type { ReactNode } from "react";
import { useMatch, useNavigate } from "react-router";

import { useDatasets, useProjects } from "@/lib/api/hooks";
import { datasetName } from "@/lib/format";
import { useTheme } from "@/lib/theme";

function Item({
  onSelect,
  icon,
  children,
  hint,
}: {
  onSelect: () => void;
  icon: ReactNode;
  children: ReactNode;
  hint?: ReactNode;
}) {
  return (
    <Command.Item
      onSelect={onSelect}
      className="flex h-9 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 text-[13px] text-fg-muted data-[selected=true]:bg-surface-2 data-[selected=true]:text-fg [&_svg]:size-4 [&_svg]:text-fg-subtle"
    >
      {icon}
      <span className="flex-1 truncate">{children}</span>
      {hint ? <span className="text-xs text-fg-subtle">{hint}</span> : null}
    </Command.Item>
  );
}

const groupClass =
  "[&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-2xs [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-fg-subtle";

export function CommandPalette({
  open,
  onOpenChange,
  onNewProject,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onNewProject: () => void;
}) {
  const navigate = useNavigate();
  const { preference, setPreference } = useTheme();
  const { data: projects } = useProjects();
  const activeProjectId = useMatch("/projects/:projectId/*")?.params.projectId;
  const { data: datasets } = useDatasets(activeProjectId);

  const run = (action: () => void) => {
    onOpenChange(false);
    action();
  };

  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/25 data-[state=open]:animate-fade-in dark:bg-black/55" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          className="fixed top-[14vh] left-1/2 z-50 w-[calc(100vw-2rem)] max-w-xl -translate-x-1/2 overflow-hidden rounded-xl border border-border bg-surface shadow-lg outline-none data-[state=open]:animate-pop"
        >
          <DialogPrimitive.Title className="sr-only">Command menu</DialogPrimitive.Title>
          <Command loop className="flex flex-col">
            <Command.Input
              placeholder="Search projects, datasets and actions…"
              className="h-12 w-full border-b border-border bg-transparent px-4 text-sm text-fg outline-none placeholder:text-fg-subtle"
            />
            <Command.List className="max-h-[min(60vh,420px)] overflow-y-auto p-1.5">
              <Command.Empty className="py-10 text-center text-[13px] text-fg-subtle">
                No results.
              </Command.Empty>

              {datasets?.length ? (
                <Command.Group heading="Datasets in this project" className={groupClass}>
                  {datasets.map((dataset) => (
                    <Item
                      key={dataset.id}
                      icon={<Table2 />}
                      hint={
                        dataset.row_count != null ? `${dataset.row_count.toLocaleString()} rows` : undefined
                      }
                      onSelect={() =>
                        run(() => navigate(`/projects/${dataset.project_id}/datasets/${dataset.id}`))
                      }
                    >
                      {datasetName(dataset.filename)}
                    </Item>
                  ))}
                </Command.Group>
              ) : null}

              {projects?.length ? (
                <Command.Group heading="Projects" className={groupClass}>
                  {projects.map((project) => (
                    <Item
                      key={project.id}
                      icon={<FolderOpen />}
                      onSelect={() => run(() => navigate(`/projects/${project.id}`))}
                    >
                      {project.name}
                    </Item>
                  ))}
                </Command.Group>
              ) : null}

              <Command.Group heading="Actions" className={groupClass}>
                <Item icon={<Plus />} onSelect={() => run(onNewProject)}>
                  New project
                </Item>
                <Item icon={<Home />} onSelect={() => run(() => navigate("/"))}>
                  All projects
                </Item>
                <Item icon={<Activity />} onSelect={() => run(() => navigate("/status"))}>
                  System status
                </Item>
              </Command.Group>

              <Command.Group heading="Theme" className={groupClass}>
                <Item
                  icon={<Sun />}
                  hint={preference === "light" ? "Current" : undefined}
                  onSelect={() => run(() => setPreference("light"))}
                >
                  Light theme
                </Item>
                <Item
                  icon={<Moon />}
                  hint={preference === "dark" ? "Current" : undefined}
                  onSelect={() => run(() => setPreference("dark"))}
                >
                  Dark theme
                </Item>
                <Item
                  icon={<Monitor />}
                  hint={preference === "system" ? "Current" : undefined}
                  onSelect={() => run(() => setPreference("system"))}
                >
                  Match system
                </Item>
              </Command.Group>
            </Command.List>
          </Command>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
