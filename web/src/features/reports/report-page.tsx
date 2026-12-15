import "@fontsource-variable/source-serif-4";

import { Download, FileCode2, FileJson, FileText, MoreHorizontal, Trash2 } from "lucide-react";
import { isValidElement, type ReactNode, useMemo, useState } from "react";
import Markdown from "react-markdown";
import { Link, useNavigate, useParams } from "react-router";
import remarkGfm from "remark-gfm";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { SqlBlock } from "@/components/sql-block";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown";
import { Skeleton } from "@/components/ui/skeleton";
import { QueryErrorState } from "@/features/system/error-pages";
import { apiUrl } from "@/lib/api/client";
import { useDeleteReport, useProject, useReport } from "@/lib/api/hooks";
import type { ReportFormat } from "@/lib/api/types";
import { datasetName, formatDateTime, pluralize } from "@/lib/format";

function slug(text: string) {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

function textOf(children: React.ReactNode): string {
  if (typeof children === "string" || typeof children === "number") return String(children);
  if (Array.isArray(children)) return children.map(textOf).join("");
  if (children && typeof children === "object" && "props" in children) {
    return textOf((children as { props: { children?: React.ReactNode } }).props.children);
  }
  return "";
}

const formats: { format: ReportFormat; label: string; icon: React.ReactNode }[] = [
  { format: "pdf", label: "PDF document", icon: <FileText /> },
  { format: "md", label: "Markdown", icon: <FileCode2 /> },
  { format: "json", label: "JSON", icon: <FileJson /> },
];

export default function ReportPage() {
  const { projectId = "", reportId = "" } = useParams();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const report = useReport(reportId);
  const deleteReport = useDeleteReport(projectId);
  const [confirmDelete, setConfirmDelete] = useState(false);

  // The page renders its own title block, so drop the document's leading H1
  // and the provenance line beneath it (both are shown in the header).
  const body = useMemo(
    () =>
      report.data?.markdown.replace(/^\s*#\s[^\n]*\n+/, "").replace(/^[^\n#]*\bGenerated\b[^\n]*\n+/, "") ??
      "",
    [report.data?.markdown],
  );
  const toc = useMemo(
    () =>
      [...body.matchAll(/^##\s+(.+)$/gm)].map((match) => ({ title: match[1]!.trim(), id: slug(match[1]!) })),
    [body],
  );

  if (report.error) return <QueryErrorState error={report.error} entity="report" />;
  const r = report.data;

  return (
    <div className="min-h-full">
      <div className="sticky top-0 z-10 flex h-12 items-center justify-between gap-3 border-b border-border bg-surface/85 px-6 backdrop-blur lg:px-10">
        <nav className="flex min-w-0 items-center gap-1.5 text-xs text-fg-subtle" aria-label="Breadcrumb">
          <Link to="/" className="shrink-0 hover:text-fg">
            Projects
          </Link>
          <span className="text-fg-faint">/</span>
          <Link to={`/projects/${projectId}`} className="truncate hover:text-fg">
            {project.data?.name ?? "…"}
          </Link>
          <span className="text-fg-faint">/</span>
          <span className="shrink-0 text-fg-muted">Report</span>
        </nav>
        {r ? (
          <div className="flex items-center gap-1.5">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button size="sm" variant="primary">
                  <Download />
                  Export
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuLabel>Download as</DropdownMenuLabel>
                {formats.map(({ format, label, icon }) => (
                  <DropdownMenuItem key={format} icon={icon} asChild>
                    <a href={apiUrl(`/reports/${r.id}/export`, { format })} download>
                      {label}
                    </a>
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button size="icon-sm" variant="ghost" aria-label="Report actions">
                  <MoreHorizontal />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuItem icon={<Trash2 />} destructive onSelect={() => setConfirmDelete(true)}>
                  Delete report
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        ) : null}
      </div>

      <div className="mx-auto flex max-w-5xl gap-12 px-6 pt-12 pb-24 lg:px-10">
        <article className="min-w-0 flex-1">
          {r ? (
            <>
              <header className="mb-10 border-b border-border pb-8">
                <p className="text-xs font-medium text-fg-subtle">Analytical report</p>
                <h1 className="mt-3 font-serif text-[28px] leading-[1.15] font-semibold tracking-[-0.015em] text-balance text-fg sm:text-[34px]">
                  {r.title}
                </h1>
                <p className="mt-4 flex flex-wrap gap-x-2 text-[13px] text-fg-muted">
                  {r.dataset_name ? <span>{datasetName(r.dataset_name)}</span> : null}
                  <span className="text-fg-faint">·</span>
                  <span>{pluralize(r.analysis_count, "finding")}</span>
                  <span className="text-fg-faint">·</span>
                  <span>{formatDateTime(r.created_at)}</span>
                </p>
              </header>
              <div
                className="prose max-w-none prose-neutral dark:prose-invert prose-headings:scroll-mt-20 prose-headings:font-serif prose-headings:font-semibold prose-headings:tracking-[-0.01em] prose-h2:mt-12 prose-h2:border-t prose-h2:border-border prose-h2:pt-8 prose-h2:text-[22px] prose-h3:text-[17px] prose-p:text-[15px] prose-p:leading-[1.75] prose-a:text-info prose-strong:text-fg prose-code:rounded prose-code:bg-surface-2 prose-code:px-1 prose-code:py-0.5 prose-code:text-[0.85em] prose-code:font-normal prose-code:before:content-none prose-code:after:content-none prose-pre:border prose-pre:border-border prose-pre:bg-surface-2 prose-pre:text-fg prose-li:text-[15px] prose-table:text-[13px] prose-th:bg-surface-2 prose-th:px-3 prose-th:py-2 prose-th:font-sans prose-th:font-medium prose-th:tracking-normal prose-td:px-3 prose-td:py-2 prose-hr:border-border [&_h2:first-child]:mt-0 [&_h2:first-child]:border-0 [&_h2:first-child]:pt-0 [&_table]:overflow-hidden [&_table]:rounded-lg [&_table]:border [&_table]:border-border [&_td]:tabular-nums"
                style={
                  {
                    "--tw-prose-body": "var(--fg-muted)",
                    "--tw-prose-headings": "var(--fg)",
                    "--tw-prose-bullets": "var(--fg-faint)",
                    "--tw-prose-counters": "var(--fg-subtle)",
                    "--tw-prose-th-borders": "var(--border)",
                    "--tw-prose-td-borders": "var(--border)",
                    "--tw-prose-quotes": "var(--fg)",
                    "--tw-prose-quote-borders": "var(--border-strong)",
                    "--tw-prose-invert-body": "var(--fg-muted)",
                    "--tw-prose-invert-headings": "var(--fg)",
                    "--tw-prose-invert-bullets": "var(--fg-faint)",
                    "--tw-prose-invert-th-borders": "var(--border)",
                    "--tw-prose-invert-td-borders": "var(--border)",
                  } as React.CSSProperties
                }
              >
                <Markdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    h2: ({ children }) => <h2 id={slug(textOf(children))}>{children}</h2>,
                    pre: ({ children }) => {
                      const code = isValidElement<{ className?: string; children?: ReactNode }>(children)
                        ? children
                        : null;
                      if (code?.props.className?.includes("language-sql")) {
                        return (
                          <SqlBlock className="not-prose my-5" sql={textOf(code.props.children).trim()} />
                        );
                      }
                      return <pre>{children}</pre>;
                    },
                  }}
                >
                  {body}
                </Markdown>
              </div>
            </>
          ) : (
            <div className="space-y-4">
              <Skeleton className="h-4 w-32" />
              <Skeleton className="h-10 w-3/4" />
              <Skeleton className="mt-10 h-64" />
            </div>
          )}
        </article>

        {toc.length > 2 ? (
          <aside className="hidden w-52 shrink-0 xl:block">
            <div className="sticky top-24">
              <p className="mb-3 text-xs font-medium text-fg-subtle">On this page</p>
              <ul className="space-y-2 border-l border-border">
                {toc.map((item) => (
                  <li key={item.id}>
                    <a
                      href={`#${item.id}`}
                      className="-ml-px block border-l border-transparent pl-3 text-[13px] leading-snug text-fg-muted transition-colors hover:border-fg-subtle hover:text-fg"
                    >
                      {item.title.replace(/^\d+\.\s*/, "")}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          </aside>
        ) : null}
      </div>

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title="Delete this report?"
        description="The report will be permanently removed. The dataset and its answers are not affected."
        confirmLabel="Delete report"
        onConfirm={async () => {
          await deleteReport.mutateAsync(reportId);
          toast.success("Report deleted");
          navigate(`/projects/${projectId}`);
        }}
      />
    </div>
  );
}
