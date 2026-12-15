import { FileText, MoreHorizontal, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Outlet, useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown";
import { Skeleton } from "@/components/ui/skeleton";
import { GenerateReportDialog } from "@/features/reports/generate-report-dialog";
import { QueryErrorState } from "@/features/system/error-pages";
import { useDataset, useDeleteDataset, useProject } from "@/lib/api/hooks";
import { cn } from "@/lib/cn";
import { datasetName, formatBytes, formatNumber, formatRelative } from "@/lib/format";

const tabs = [
  { to: "", label: "Ask", end: true },
  { to: "profile", label: "Profile", end: false },
  { to: "data", label: "Data", end: false },
];

export default function DatasetLayout() {
  const { projectId = "", datasetId = "" } = useParams();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const dataset = useDataset(datasetId);
  const deleteDataset = useDeleteDataset(projectId);
  const [reportOpen, setReportOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  if (dataset.error) return <QueryErrorState error={dataset.error} entity="dataset" />;
  const d = dataset.data;
  const base = `/projects/${projectId}/datasets/${datasetId}`;

  return (
    <div className="flex h-full flex-col">
      <header className="shrink-0 border-b border-border">
        {/* Same column as the Profile and Data views below, so left edges line up. */}
        <div className="mx-auto w-full max-w-6xl px-6 pt-5 lg:px-10">
          <nav className="flex items-center gap-1.5 text-xs text-fg-subtle" aria-label="Breadcrumb">
            <Link to="/" className="hover:text-fg">
              Projects
            </Link>
            <span className="text-fg-faint">/</span>
            <Link to={`/projects/${projectId}`} className="truncate hover:text-fg">
              {project.data?.name ?? "…"}
            </Link>
          </nav>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              {d ? (
                <div className="flex items-center gap-2.5">
                  <h1 className="truncate text-xl font-semibold tracking-[-0.02em] text-fg">
                    {datasetName(d.filename)}
                  </h1>
                  {d.processing_status === "FAILED" ? <Badge tone="critical">Processing failed</Badge> : null}
                </div>
              ) : (
                <Skeleton className="h-7 w-48" />
              )}
              {d ? (
                <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-fg-subtle">
                  <span className="font-mono">{d.filename}</span>
                  <span className="text-fg-faint">·</span>
                  <span className="tabular">{formatNumber(d.row_count ?? 0)} rows</span>
                  <span className="text-fg-faint">·</span>
                  <span className="tabular">{d.column_count ?? 0} columns</span>
                  <span className="hidden text-fg-faint sm:inline">·</span>
                  <span className="hidden sm:inline">{formatBytes(d.file_size)}</span>
                  <span className="hidden text-fg-faint sm:inline">·</span>
                  <span className="hidden sm:inline">Added {formatRelative(d.created_at)}</span>
                </p>
              ) : (
                <Skeleton className="mt-2 h-3.5 w-72" />
              )}
            </div>
            {d ? (
              <div className="flex items-center gap-2">
                <Button onClick={() => setReportOpen(true)}>
                  <FileText />
                  Compile report
                </Button>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button size="icon" aria-label="Dataset actions">
                      <MoreHorizontal />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent>
                    <DropdownMenuItem icon={<Trash2 />} destructive onSelect={() => setConfirmDelete(true)}>
                      Delete dataset
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            ) : null}
          </div>
          <nav className="mt-4 -mb-px flex gap-5" aria-label="Dataset views">
            {tabs.map((tab) => (
              <NavLink
                key={tab.label}
                to={tab.to ? `${base}/${tab.to}` : base}
                end={tab.end}
                className={({ isActive }) =>
                  cn(
                    "border-b-2 pb-2.5 text-[13px] font-medium transition-colors",
                    isActive ? "border-ink text-fg" : "border-transparent text-fg-subtle hover:text-fg",
                  )
                }
              >
                {tab.label}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>

      {/* Bottom scroll padding keeps focused controls and the newest answer clear of the sticky composer. */}
      <div className="relative min-h-0 flex-1 scroll-pb-40 overflow-y-auto" id="dataset-scroll">
        {d?.processing_status === "FAILED" ? (
          <div className="mx-auto max-w-lg px-6 py-20 text-center">
            <h2 className="text-sm font-semibold">This file couldn’t be processed</h2>
            <p className="mt-2 text-[13px] text-fg-muted">{d.processing_error}</p>
          </div>
        ) : (
          // Keyed so drafts and scroll state never carry over to another dataset.
          <Outlet key={datasetId} />
        )}
      </div>

      {d ? <GenerateReportDialog dataset={d} open={reportOpen} onOpenChange={setReportOpen} /> : null}
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${d?.filename}?`}
        description="The file, its profile, every question asked of it and any reports built from it will be removed."
        confirmLabel="Delete dataset"
        onConfirm={async () => {
          await deleteDataset.mutateAsync(datasetId);
          toast.success("Dataset deleted");
          navigate(`/projects/${projectId}`);
        }}
      />
    </div>
  );
}
