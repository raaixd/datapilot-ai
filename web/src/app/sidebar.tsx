import { ChevronRight, Monitor, Moon, Plus, Search, Sun, Table2 } from "lucide-react";
import { NavLink, useMatch } from "react-router";

import { LogoMark } from "@/components/logo";
import { StatusDot } from "@/components/ui/badge";
import { Kbd } from "@/components/ui/kbd";
import { modKeyLabel } from "@/lib/platform";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip } from "@/components/ui/tooltip";
import { useDatasets, useHealth, useProjects } from "@/lib/api/hooks";
import { cn } from "@/lib/cn";
import { datasetName } from "@/lib/format";
import { useTheme, type ThemePreference } from "@/lib/theme";

import { engineLabel } from "./engine";

function SidebarLink({
  to,
  end,
  children,
  depth = 0,
  onNavigate,
}: {
  to: string;
  end?: boolean;
  children: React.ReactNode;
  depth?: 0 | 1;
  onNavigate?: () => void;
}) {
  return (
    <NavLink
      to={to}
      end={end}
      onClick={onNavigate}
      className={({ isActive }) =>
        cn(
          "flex h-7 items-center gap-2 rounded-md pr-2 text-[13px] transition-colors",
          depth === 0 ? "pl-2" : "pl-7",
          isActive ? "bg-surface-3/70 font-medium text-fg" : "text-fg-muted hover:bg-surface-2 hover:text-fg",
        )
      }
    >
      {children}
    </NavLink>
  );
}

function ProjectDatasets({ projectId, onNavigate }: { projectId: string; onNavigate?: () => void }) {
  const { data: datasets, isLoading } = useDatasets(projectId);
  if (isLoading) return <Skeleton className="my-1 ml-7 h-4 w-28" />;
  if (!datasets?.length) return null;
  return (
    <div className="mt-0.5 mb-1 space-y-px">
      {datasets.map((dataset) => (
        <SidebarLink
          key={dataset.id}
          to={`/projects/${projectId}/datasets/${dataset.id}`}
          depth={1}
          onNavigate={onNavigate}
        >
          <Table2 className="size-3.5 shrink-0 text-fg-subtle" />
          <span className="truncate">{datasetName(dataset.filename)}</span>
        </SidebarLink>
      ))}
    </div>
  );
}

const themeOrder: ThemePreference[] = ["system", "light", "dark"];
const themeIcon = { system: Monitor, light: Sun, dark: Moon };

function ThemeSwitch() {
  const { preference, setPreference } = useTheme();
  return (
    <div className="flex items-center rounded-lg bg-surface-2 p-0.5" role="radiogroup" aria-label="Theme">
      {themeOrder.map((option) => {
        const Icon = themeIcon[option];
        const active = preference === option;
        return (
          <Tooltip key={option} content={`${option[0]!.toUpperCase()}${option.slice(1)} theme`}>
            <button
              type="button"
              role="radio"
              aria-checked={active}
              aria-label={`${option} theme`}
              onClick={() => setPreference(option)}
              className={cn(
                "grid size-6 cursor-pointer place-items-center rounded-md transition-colors",
                active ? "bg-surface text-fg shadow-sm dark:bg-surface-3" : "text-fg-subtle hover:text-fg",
              )}
            >
              <Icon className="size-3.5" />
            </button>
          </Tooltip>
        );
      })}
    </div>
  );
}

export function Sidebar({
  onOpenPalette,
  onNewProject,
  onNavigate,
}: {
  onOpenPalette: () => void;
  onNewProject: () => void;
  onNavigate?: () => void;
}) {
  const { data: projects, isLoading } = useProjects();
  const { data: health, isError: healthError } = useHealth();
  const projectMatch = useMatch("/projects/:projectId/*");
  const activeProjectId = projectMatch?.params.projectId;

  return (
    <nav className="flex h-full flex-col" aria-label="Main">
      <div className="flex h-14 items-center px-4">
        <NavLink to="/" onClick={onNavigate} className="flex items-center gap-2 rounded-md">
          <LogoMark className="size-[22px]" />
          <span className="text-[15px] font-semibold tracking-[-0.02em]">Veridex</span>
        </NavLink>
      </div>

      <div className="px-3">
        <button
          type="button"
          onClick={onOpenPalette}
          className="flex h-8 w-full cursor-pointer items-center gap-2 rounded-lg border border-border bg-surface px-2.5 text-[13px] text-fg-subtle shadow-sm transition-colors hover:border-border-strong hover:text-fg-muted"
        >
          <Search className="size-3.5" />
          <span className="flex-1 text-left">Search…</span>
          <span className="flex gap-0.5">
            <Kbd>{modKeyLabel}</Kbd>
            <Kbd>K</Kbd>
          </span>
        </button>
      </div>

      <div className="mt-6 min-h-0 flex-1 overflow-y-auto px-3 pb-4">
        <div className="mb-1 flex h-6 items-center justify-between pr-1 pl-2">
          <NavLink
            to="/"
            end
            onClick={onNavigate}
            className="text-xs font-medium text-fg-subtle hover:text-fg"
          >
            Projects
          </NavLink>
          <Tooltip content="New project">
            <button
              type="button"
              onClick={onNewProject}
              aria-label="New project"
              className="grid size-5 cursor-pointer place-items-center rounded text-fg-subtle transition-colors hover:bg-surface-2 hover:text-fg"
            >
              <Plus className="size-3.5" />
            </button>
          </Tooltip>
        </div>

        {isLoading ? (
          <div className="space-y-2 px-2 pt-1">
            <Skeleton className="h-4 w-32" />
            <Skeleton className="h-4 w-24" />
          </div>
        ) : projects?.length ? (
          <ul className="space-y-px">
            {projects.map((project) => {
              const active = project.id === activeProjectId;
              return (
                <li key={project.id}>
                  <SidebarLink to={`/projects/${project.id}`} end onNavigate={onNavigate}>
                    <ChevronRight
                      className={cn(
                        "size-3.5 shrink-0 text-fg-faint transition-transform duration-200",
                        active && "rotate-90 text-fg-subtle",
                      )}
                    />
                    <span className="truncate">{project.name}</span>
                    {project.dataset_count > 0 && !active ? (
                      <span className="tabular ml-auto text-2xs text-fg-subtle">{project.dataset_count}</span>
                    ) : null}
                  </SidebarLink>
                  {active ? <ProjectDatasets projectId={project.id} onNavigate={onNavigate} /> : null}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="px-2 py-1 text-xs text-fg-subtle">No projects yet.</p>
        )}
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-border px-3 py-3">
        <NavLink
          to="/status"
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex min-w-0 items-center gap-2 rounded-md px-2 py-1 text-xs transition-colors",
              isActive ? "bg-surface-2 text-fg" : "text-fg-subtle hover:bg-surface-2 hover:text-fg",
            )
          }
        >
          <StatusDot tone={healthError ? "critical" : health ? "good" : "neutral"} />
          <span className="truncate">
            {healthError ? "API unreachable" : health ? engineLabel(health) : "Connecting…"}
          </span>
        </NavLink>
        <ThemeSwitch />
      </div>
    </nav>
  );
}
