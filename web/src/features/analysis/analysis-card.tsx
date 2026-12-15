import {
  BarChart3,
  ChevronRight,
  Code2,
  Compass,
  Copy,
  CornerDownRight,
  Download,
  HelpCircle,
  Info,
  MoreHorizontal,
  RefreshCw,
  ShieldX,
  Table as TableIcon,
  Trash2,
  TrendingDown,
  TrendingUp,
  TriangleAlert,
} from "lucide-react";
import { useState, type ReactNode } from "react";

import { DataTable } from "@/components/data-table";
import { SqlBlock } from "@/components/sql-block";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown";
import { Segmented } from "@/components/ui/segmented";
import { Tooltip } from "@/components/ui/tooltip";
import type { Analysis } from "@/lib/api/types";
import { cn } from "@/lib/cn";
import { formatDateTime, formatDuration, formatRelative } from "@/lib/format";

import { AnalysisChart } from "./charts";
import { downloadCsv, slugify } from "./csv";
import { PipelineTrace } from "./pipeline-trace";
import { deriveStats, isAdditive, type Stat } from "./stats";

type View = "chart" | "table" | "sql";

/**
 * Only surface quality issues that can affect this answer: dataset-wide ones
 * (duplicates, column "*") and those on columns the query actually touches.
 */
function relevantWarnings(analysis: Analysis) {
  const sql = (analysis.sql ?? "").toLowerCase();
  return analysis.data_quality_warnings.filter((warning) => {
    if (warning.column === "*") return true;
    const column = warning.column.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return new RegExp(`(^|[^a-z0-9_])"?${column}"?([^a-z0-9_]|$)`).test(sql);
  });
}

function StatTile({ stat }: { stat: Stat }) {
  return (
    <div className="min-w-0 bg-surface px-4 py-3">
      <div className="truncate text-xs text-fg-subtle">{stat.label}</div>
      <div className="mt-1 flex items-baseline gap-1.5">
        {stat.tone ? (
          stat.tone === "up" ? (
            <TrendingUp className="size-4 shrink-0 self-center text-good" aria-label="Up" />
          ) : (
            <TrendingDown className="size-4 shrink-0 self-center text-critical" aria-label="Down" />
          )
        ) : null}
        <span className="truncate text-xl font-semibold tracking-[-0.02em] text-fg" title={stat.exact}>
          {stat.value}
        </span>
      </div>
      {stat.detail ? (
        <div className="mt-0.5 line-clamp-2 text-xs text-fg-muted" title={stat.detail}>
          {stat.detail}
        </div>
      ) : null}
    </div>
  );
}

function ResultBody({ analysis }: { analysis: Analysis }) {
  const hasChart = Boolean(analysis.chart && analysis.rows.length > 1);
  const hasTable = analysis.rows.length > 0;
  const [view, setView] = useState<View>(hasChart ? "chart" : hasTable ? "table" : "sql");
  const [traceOpen, setTraceOpen] = useState(false);
  const stats = deriveStats(analysis);
  const warnings = relevantWarnings(analysis);

  const views = [
    ...(hasChart ? [{ value: "chart" as const, label: "Chart", icon: <BarChart3 /> }] : []),
    ...(hasTable ? [{ value: "table" as const, label: "Table", icon: <TableIcon /> }] : []),
    ...(analysis.sql ? [{ value: "sql" as const, label: "SQL", icon: <Code2 /> }] : []),
  ];

  return (
    <>
      {analysis.insight ? (
        <p className="text-[15px] leading-relaxed text-pretty text-fg">{analysis.insight}</p>
      ) : null}

      {stats.length ? (
        <div
          className={cn(
            "mt-4 grid gap-px overflow-hidden rounded-lg border border-border bg-border",
            stats.length === 1 && "grid-cols-1",
            stats.length === 2 && "grid-cols-2",
            stats.length === 3 && "grid-cols-3",
            stats.length >= 4 && "grid-cols-2 sm:grid-cols-4",
          )}
        >
          {stats.map((stat) => (
            <StatTile key={stat.label} stat={stat} />
          ))}
        </div>
      ) : null}

      {views.length ? (
        <div className="mt-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            {views.length > 1 ? (
              <Segmented value={view} onChange={setView} options={views} aria-label="Result view" />
            ) : (
              <span />
            )}
            <span className="tabular text-xs text-fg-subtle">
              {analysis.row_count} {analysis.row_count === 1 ? "row" : "rows"}
              {analysis.sql ? ` · ${formatDuration(analysis.timings.sql_ms)}` : ""}
            </span>
          </div>
          <div className="animate-fade-in" key={view}>
            {view === "chart" && analysis.chart ? (
              <AnalysisChart
                rows={analysis.rows}
                spec={analysis.chart}
                additive={isAdditive(analysis.plan?.aggregation)}
              />
            ) : null}
            {view === "table" ? (
              <DataTable columns={analysis.columns} rows={analysis.rows} maxHeight={340} />
            ) : null}
            {view === "sql" && analysis.sql ? <SqlBlock sql={analysis.sql} /> : null}
          </div>
        </div>
      ) : null}

      {analysis.notes.length || warnings.length ? (
        <ul className="mt-4 space-y-1.5">
          {analysis.notes.map((note) => (
            <li key={note} className="flex gap-2 text-xs text-fg-muted">
              <Info className="mt-px size-3.5 shrink-0 text-info" />
              {note}
            </li>
          ))}
          {warnings.map((warning) => (
            <li key={`${warning.column}-${warning.issue}`} className="flex gap-2 text-xs text-fg-muted">
              <TriangleAlert className="mt-px size-3.5 shrink-0 text-warning" />
              <span>{warning.message}</span>
            </li>
          ))}
        </ul>
      ) : null}

      <div className="mt-5 border-t border-border pt-3">
        <button
          type="button"
          onClick={() => setTraceOpen((open) => !open)}
          aria-expanded={traceOpen}
          className="flex cursor-pointer items-center gap-1.5 text-xs font-medium text-fg-muted transition-colors hover:text-fg"
        >
          <ChevronRight className={cn("size-3.5 transition-transform", traceOpen && "rotate-90")} />
          How this answer was computed
          {analysis.retry_count ? (
            <Badge tone="warning" className="ml-1">
              {analysis.retry_count} repair{analysis.retry_count > 1 ? "s" : ""}
            </Badge>
          ) : null}
        </button>
        {traceOpen ? (
          <div className="mt-4 animate-fade-in pl-1">
            <PipelineTrace analysis={analysis} />
          </div>
        ) : null}
      </div>
    </>
  );
}

const statusPresentation: Record<
  Exclude<Analysis["status"], "completed">,
  { icon: ReactNode; title: string; className: string }
> = {
  needs_clarification: {
    icon: <HelpCircle />,
    title: "Which did you mean?",
    className: "bg-warning-bg text-warning",
  },
  out_of_scope: {
    icon: <Compass />,
    title: "Outside this dataset",
    className: "bg-surface-2 text-fg-muted",
  },
  refused: {
    icon: <ShieldX />,
    title: "Not allowed — read-only analysis only",
    className: "bg-critical-bg text-critical",
  },
  failed: {
    icon: <TriangleAlert />,
    title: "Couldn’t answer this one",
    className: "bg-critical-bg text-critical",
  },
};

function NonAnswer({
  analysis,
  onAsk,
  busy,
}: {
  analysis: Analysis;
  onAsk: (question: string) => void;
  busy: boolean;
}) {
  const presentation = statusPresentation[analysis.status as Exclude<Analysis["status"], "completed">];
  return (
    <div className="flex gap-3">
      <span
        className={cn(
          "grid size-7 shrink-0 place-items-center rounded-lg [&_svg]:size-4",
          presentation.className,
        )}
      >
        {presentation.icon}
      </span>
      <div className="min-w-0 pt-0.5">
        <p className="text-[13px] font-medium text-fg">{presentation.title}</p>
        {analysis.message ? (
          <p className="mt-1 text-[13.5px] leading-relaxed text-pretty text-fg-muted">{analysis.message}</p>
        ) : null}
        {analysis.clarifications.length ? (
          <div className="mt-3.5 flex flex-wrap gap-1.5">
            {analysis.clarifications.map((option) => (
              <Tooltip key={option.question} content={option.question}>
                <Button size="sm" disabled={busy} onClick={() => onAsk(option.question)}>
                  {option.label}
                  {option.label.toLowerCase() !== option.column.replace(/_/g, " ").toLowerCase() ? (
                    <span className="font-mono text-2xs font-normal text-fg-subtle">{option.column}</span>
                  ) : null}
                </Button>
              </Tooltip>
            ))}
          </div>
        ) : null}
        {analysis.status === "failed" ? (
          <Button size="sm" className="mt-3" disabled={busy} onClick={() => onAsk(analysis.question)}>
            <RefreshCw />
            Try again
          </Button>
        ) : null}
      </div>
    </div>
  );
}

export function AnalysisCard({
  analysis,
  onAsk,
  onDelete,
  busy,
}: {
  analysis: Analysis;
  onAsk: (question: string) => void;
  onDelete: () => void;
  busy: boolean;
}) {
  const completed = analysis.status === "completed";
  return (
    <article className="group/card animate-rise" aria-label={analysis.question}>
      <header className="mb-3 flex items-start gap-3">
        <h3 className="min-w-0 flex-1 pt-0.5 text-[15px] leading-snug font-semibold tracking-[-0.01em] text-balance [overflow-wrap:anywhere] text-fg">
          {analysis.question}
        </h3>
        <div className="flex shrink-0 items-center gap-1">
          <Tooltip content={formatDateTime(analysis.created_at)}>
            <span className="text-xs text-fg-subtle">{formatRelative(analysis.created_at)}</span>
          </Tooltip>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Answer actions"
                className="opacity-60 group-hover/card:opacity-100 data-[state=open]:opacity-100"
              >
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuItem
                icon={<RefreshCw />}
                disabled={busy}
                onSelect={() => onAsk(analysis.question)}
              >
                Ask again
              </DropdownMenuItem>
              <DropdownMenuItem
                icon={<Copy />}
                onSelect={() => navigator.clipboard?.writeText(analysis.question)}
              >
                Copy question
              </DropdownMenuItem>
              {analysis.rows.length ? (
                <DropdownMenuItem
                  icon={<Download />}
                  onSelect={() =>
                    downloadCsv(`${slugify(analysis.question)}.csv`, analysis.columns, analysis.rows)
                  }
                >
                  Download result as CSV
                </DropdownMenuItem>
              ) : null}
              <DropdownMenuSeparator />
              <DropdownMenuItem icon={<Trash2 />} destructive onSelect={onDelete}>
                Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>

      <div className="rounded-xl border border-border bg-surface p-5 shadow-sm">
        {completed ? (
          <ResultBody analysis={analysis} />
        ) : (
          <NonAnswer analysis={analysis} onAsk={onAsk} busy={busy} />
        )}
      </div>

      {completed && analysis.follow_up_questions.length ? (
        <div className="mt-3 flex flex-wrap gap-1.5 pl-1">
          {analysis.follow_up_questions.map((question) => (
            <button
              key={question}
              type="button"
              disabled={busy}
              onClick={() => onAsk(question)}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-left text-xs text-fg-muted shadow-sm transition-colors hover:border-border-strong hover:text-fg disabled:cursor-default disabled:opacity-50"
            >
              <CornerDownRight className="size-3 shrink-0 text-fg-faint" />
              {question}
            </button>
          ))}
        </div>
      ) : null}
    </article>
  );
}

export function PendingCard({ question }: { question: string }) {
  return (
    <article className="animate-rise" aria-busy aria-label={`Analyzing: ${question}`}>
      <h3 className="mb-3 pt-0.5 text-[15px] leading-snug font-semibold tracking-[-0.01em] text-fg">
        {question}
      </h3>
      <div className="rounded-xl border border-border bg-surface p-5 shadow-sm">
        <div className="flex items-center gap-2 text-[13px] text-fg-muted">
          <span className="relative flex size-2">
            <span className="absolute inset-0 animate-ping rounded-full bg-series-1 opacity-50" />
            <span className="relative size-2 rounded-full bg-series-1" />
          </span>
          Planning, validating and running the query…
        </div>
        <div className="mt-4 space-y-2">
          <div className="skeleton h-3.5 w-11/12 rounded" />
          <div className="skeleton h-3.5 w-3/5 rounded" />
        </div>
        <div className="skeleton mt-5 h-40 rounded-lg" />
      </div>
    </article>
  );
}
