import { FileText, MoreHorizontal, Pencil, Table2, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { FileDropzone } from "@/components/file-dropzone";
import { Page, PageHeader, SectionTitle } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown";
import { Skeleton } from "@/components/ui/skeleton";
import { useDatasetIntake } from "@/features/datasets/use-upload";
import { QueryErrorState } from "@/features/system/error-pages";
import {
  useDatasets,
  useDeleteDataset,
  useDeleteProject,
  useProject,
  useReports,
  useSamples,
} from "@/lib/api/hooks";
import type { Dataset } from "@/lib/api/types";
import { ACCEPTED_EXTENSIONS } from "@/lib/files";
import { datasetName, formatBytes, formatNumber, formatRelative, pluralize } from "@/lib/format";

import { EditProjectDialog } from "./rename-project-dialog";

function StatusBadge({ status }: { status: Dataset["processing_status"] }) {
  if (status === "READY") return null;
  if (status === "FAILED") return <Badge tone="critical">Failed</Badge>;
  return <Badge tone="info">Processing</Badge>;
}

function DatasetRow({ dataset, onDelete }: { dataset: Dataset; onDelete: () => void }) {
  const navigate = useNavigate();
  const href = `/projects/${dataset.project_id}/datasets/${dataset.id}`;
  return (
    <tr
      className="group cursor-pointer transition-colors hover:bg-surface-2/60"
      onClick={() => navigate(href)}
    >
      <td className="border-b border-border py-3 pr-3 pl-4">
        <Link to={href} className="flex items-center gap-3" onClick={(e) => e.stopPropagation()}>
          <span className="grid size-8 shrink-0 place-items-center rounded-lg border border-border bg-surface-2 text-fg-muted">
            <Table2 className="size-4" />
          </span>
          <span className="min-w-0">
            <span className="flex items-center gap-2">
              <span className="truncate text-[13px] font-medium text-fg">
                {datasetName(dataset.filename)}
              </span>
              <StatusBadge status={dataset.processing_status} />
            </span>
            <span className="block truncate font-mono text-2xs text-fg-subtle">{dataset.filename}</span>
          </span>
        </Link>
      </td>
      <td className="tabular hidden border-b border-border px-3 text-right text-[13px] text-fg-muted sm:table-cell">
        {dataset.row_count != null ? formatNumber(dataset.row_count) : "—"}
      </td>
      <td className="tabular hidden border-b border-border px-3 text-right text-[13px] text-fg-muted sm:table-cell">
        {dataset.column_count ?? "—"}
      </td>
      <td className="tabular hidden border-b border-border px-3 text-right text-[13px] text-fg-muted md:table-cell">
        {formatBytes(dataset.file_size)}
      </td>
      <td className="tabular hidden border-b border-border px-3 text-right text-[13px] text-fg-muted md:table-cell">
        {dataset.analysis_count}
      </td>
      <td className="hidden border-b border-border px-3 text-right text-[13px] text-fg-subtle lg:table-cell">
        {formatRelative(dataset.created_at)}
      </td>
      <td className="w-12 border-b border-border pr-3 text-right" onClick={(e) => e.stopPropagation()}>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label={`Actions for ${dataset.filename}`}>
              <MoreHorizontal />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent>
            <DropdownMenuItem icon={<Table2 />} onSelect={() => navigate(href)}>
              Open workspace
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem icon={<Trash2 />} destructive onSelect={onDelete}>
              Delete dataset
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </td>
    </tr>
  );
}

const th = "h-9 border-b border-border bg-surface-2/50 px-3 text-xs font-medium text-fg-subtle";

export function ProjectPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const datasets = useDatasets(projectId);
  const reports = useReports(projectId);
  const samples = useSamples();
  const intake = useDatasetIntake(projectId);
  const deleteProject = useDeleteProject();
  const deleteDataset = useDeleteDataset(projectId);
  const fileInput = useRef<HTMLInputElement>(null);

  const [editing, setEditing] = useState(false);
  const [confirmProjectDelete, setConfirmProjectDelete] = useState(false);
  const [datasetToDelete, setDatasetToDelete] = useState<Dataset | null>(null);

  if (project.error) return <QueryErrorState error={project.error} entity="project" />;

  const existingSampleFiles = new Set(datasets.data?.map((d) => d.filename));
  const availableSamples = samples.data?.filter((s) => !existingSampleFiles.has(s.filename)) ?? [];

  return (
    <Page>
      <PageHeader
        eyebrow={
          <Link to="/" className="transition-colors hover:text-fg">
            Projects
          </Link>
        }
        title={project.data?.name ?? <Skeleton className="h-7 w-56" />}
        description={project.data ? project.data.description : null}
        actions={
          project.data ? (
            <>
              <input
                ref={fileInput}
                type="file"
                accept={ACCEPTED_EXTENSIONS.join(",")}
                className="sr-only"
                tabIndex={-1}
                aria-hidden
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) intake.uploadFile(file);
                  event.target.value = "";
                }}
              />
              <Button variant="primary" onClick={() => fileInput.current?.click()} loading={intake.uploading}>
                {intake.uploading ? null : <Upload />}
                Upload dataset
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button size="icon" aria-label="Project actions">
                    <MoreHorizontal />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent>
                  <DropdownMenuItem icon={<Pencil />} onSelect={() => setEditing(true)}>
                    Edit details
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    icon={<Trash2 />}
                    destructive
                    onSelect={() => setConfirmProjectDelete(true)}
                  >
                    Delete project
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          ) : null
        }
      />

      <section>
        <SectionTitle>Datasets</SectionTitle>
        {datasets.isLoading ? (
          <Skeleton className="h-40 rounded-xl" />
        ) : datasets.data?.length ? (
          <div className="overflow-hidden rounded-xl border border-border">
            <table className="w-full border-separate border-spacing-0">
              <thead>
                <tr>
                  <th className={`${th} pl-4 text-left`}>Name</th>
                  <th className={`${th} hidden text-right sm:table-cell`}>Rows</th>
                  <th className={`${th} hidden text-right sm:table-cell`}>Columns</th>
                  <th className={`${th} hidden text-right md:table-cell`}>Size</th>
                  <th className={`${th} hidden text-right md:table-cell`}>Questions</th>
                  <th className={`${th} hidden text-right lg:table-cell`}>Added</th>
                  <th className={th} />
                </tr>
              </thead>
              <tbody className="[&>tr:last-child>td]:border-b-0">
                {datasets.data.map((dataset) => (
                  <DatasetRow
                    key={dataset.id}
                    dataset={dataset}
                    onDelete={() => setDatasetToDelete(dataset)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="space-y-3">
            <FileDropzone onFile={intake.uploadFile} busy={intake.uploading} />
            {availableSamples.length ? (
              <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-subtle">
                <span>No file handy? Add a sample:</span>
                {availableSamples.map((sample) => (
                  <Button
                    key={sample.id}
                    size="sm"
                    loading={intake.addingSample === sample.id}
                    disabled={Boolean(intake.addingSample)}
                    onClick={() => intake.addSample(sample.id)}
                  >
                    {sample.name}
                    <span className="font-normal text-fg-subtle">{formatNumber(sample.row_count)} rows</span>
                  </Button>
                ))}
              </div>
            ) : null}
          </div>
        )}
      </section>

      <section className="mt-12">
        <SectionTitle>Reports</SectionTitle>
        {reports.isLoading ? (
          <Skeleton className="h-24 rounded-xl" />
        ) : reports.data?.length ? (
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border">
            {reports.data.map((report) => (
              <li key={report.id}>
                <Link
                  to={`/projects/${projectId}/reports/${report.id}`}
                  className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-surface-2/60"
                >
                  <span className="grid size-8 shrink-0 place-items-center rounded-lg border border-border bg-surface-2 text-fg-muted">
                    <FileText className="size-4" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium text-fg">{report.title}</span>
                    <span className="block truncate text-xs text-fg-subtle">
                      {report.dataset_name ? `${datasetName(report.dataset_name)} · ` : ""}
                      {pluralize(report.analysis_count, "finding")}
                    </span>
                  </span>
                  <span className="text-xs text-fg-subtle">{formatRelative(report.created_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="rounded-xl border border-dashed border-border-strong px-4 py-6 text-center text-[13px] text-fg-subtle">
            No reports yet. Open a dataset, ask a few questions, then compile them into a report.
          </p>
        )}
      </section>

      {project.data ? (
        <EditProjectDialog project={project.data} open={editing} onOpenChange={setEditing} />
      ) : null}
      <ConfirmDialog
        open={confirmProjectDelete}
        onOpenChange={setConfirmProjectDelete}
        title={`Delete “${project.data?.name}”?`}
        description="This permanently deletes the project with all of its datasets, questions and reports."
        confirmLabel="Delete project"
        onConfirm={async () => {
          await deleteProject.mutateAsync(projectId);
          toast.success("Project deleted");
          navigate("/");
        }}
      />
      <ConfirmDialog
        open={Boolean(datasetToDelete)}
        onOpenChange={(open) => !open && setDatasetToDelete(null)}
        title={`Delete ${datasetToDelete?.filename}?`}
        description="The file, its profile, every question asked of it and any reports built from it will be removed."
        confirmLabel="Delete dataset"
        onConfirm={async () => {
          if (!datasetToDelete) return;
          await deleteDataset.mutateAsync(datasetToDelete.id);
          toast.success("Dataset deleted");
        }}
      />
    </Page>
  );
}
