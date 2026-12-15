import { CircleCheck, CircleX, Info, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { useParams } from "react-router";

import { Badge } from "@/components/ui/badge";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip } from "@/components/ui/tooltip";
import { QueryErrorState } from "@/features/system/error-pages";
import { useDatasetProfile } from "@/lib/api/hooks";
import type { ColumnProfile, QualityWarning, SemanticColumn, Severity } from "@/lib/api/types";
import { cn } from "@/lib/cn";
import { formatBytes, formatCompact, formatDate, formatNumber, pluralize } from "@/lib/format";

import { SemanticIcon } from "./semantic-icon";

const severityOrder: Record<Severity, number> = { critical: 0, warning: 1, info: 2 };
const severityIcon = {
  critical: <CircleX className="size-4 text-critical" />,
  warning: <TriangleAlert className="size-4 text-warning" />,
  info: <Info className="size-4 text-info" />,
};

function Kpi({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="bg-surface px-4 py-3.5">
      <div className="text-xs text-fg-subtle">{label}</div>
      <div className="mt-1 text-xl font-semibold tracking-[-0.02em] text-fg">{value}</div>
      {hint ? <div className="mt-0.5 text-xs text-fg-subtle">{hint}</div> : null}
    </div>
  );
}

function Completeness({ column }: { column: ColumnProfile }) {
  const total = column.non_null_count + column.null_count;
  const pct = total ? (column.non_null_count / total) * 100 : 100;
  return (
    <Tooltip content={`${formatNumber(column.null_count)} missing of ${formatNumber(total)}`}>
      <div className="flex items-center gap-2">
        <div className="h-1.5 w-16 overflow-hidden rounded-full bg-surface-3">
          <div
            className={cn("h-full rounded-full", pct < 95 ? "bg-warning" : "bg-fg-subtle")}
            style={{ width: `${pct}%` }}
          />
        </div>
        <span className="tabular text-xs text-fg-muted">{pct >= 99.95 ? "100" : pct.toFixed(1)}%</span>
      </div>
    </Tooltip>
  );
}

/** Min · interquartile box · max, with a median tick. */
function RangeStrip({ column }: { column: ColumnProfile }) {
  const { min, max, q25, q75, median, mean } = column;
  if (min === null || max === null) return null;
  const span = max - min || 1;
  const pos = (v: number | null) => (v === null ? null : ((v - min) / span) * 100);
  const a = pos(q25);
  const b = pos(q75);
  const m = pos(median);
  const avg = pos(mean);
  return (
    <div>
      <div className="relative h-5">
        <div className="absolute top-1/2 right-0 left-0 h-px -translate-y-1/2 bg-[var(--chart-axis)]" />
        {a !== null && b !== null ? (
          <div
            className="absolute top-1/2 h-2.5 -translate-y-1/2 rounded-sm bg-series-1/25 ring-1 ring-series-1/50"
            style={{ left: `${a}%`, width: `max(${b - a}%, 2px)` }}
          />
        ) : null}
        {m !== null ? (
          <Tooltip content={`Median ${formatNumber(median)}`}>
            <div
              className="absolute top-1/2 h-3.5 w-0.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-series-1"
              style={{ left: `${m}%` }}
            />
          </Tooltip>
        ) : null}
        {avg !== null ? (
          <Tooltip content={`Mean ${formatNumber(mean)}`}>
            <div
              className="absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rotate-45 border border-surface bg-fg-muted"
              style={{ left: `${avg}%` }}
            />
          </Tooltip>
        ) : null}
      </div>
      <div className="tabular mt-1 flex justify-between font-mono text-2xs text-fg-subtle">
        <span>{formatCompact(min)}</span>
        <span>median {formatCompact(median)}</span>
        <span>{formatCompact(max)}</span>
      </div>
    </div>
  );
}

function TopValues({ column }: { column: ColumnProfile }) {
  const entries = Object.entries(column.top_frequencies).slice(0, 5);
  if (!entries.length) return null;
  const total = column.non_null_count || 1;
  const max = Math.max(...entries.map(([, count]) => count));
  return (
    <ul className="space-y-1">
      {entries.map(([value, count]) => (
        <li key={value} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3 text-xs">
          <div className="relative h-5 min-w-0">
            <div
              className="absolute inset-y-0 left-0 rounded bg-surface-2"
              style={{ width: `${(count / max) * 100}%` }}
            />
            <span className="relative block truncate px-1.5 leading-5 text-fg">{value}</span>
          </div>
          <span className="tabular text-fg-subtle">{((count / total) * 100).toFixed(1)}%</span>
        </li>
      ))}
    </ul>
  );
}

function ColumnCard({ column, semantic }: { column: ColumnProfile; semantic?: SemanticColumn }) {
  const type = semantic?.semantic_type ?? "unknown";
  const isNumeric = column.inferred_type === "numeric" && type !== "identifier";
  const isDate = column.inferred_type === "datetime" || type === "datetime";
  return (
    <div className="flex flex-col rounded-xl border border-border bg-surface p-4 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="grid size-7 shrink-0 place-items-center rounded-md bg-surface-2 text-fg-muted">
            <SemanticIcon type={type} className="size-3.5" />
          </span>
          <div className="min-w-0">
            <div className="truncate font-mono text-[13px] font-medium text-fg">{column.name}</div>
            <div className="text-2xs text-fg-subtle">
              {type} · {column.dtype}
            </div>
          </div>
        </div>
        <Completeness column={column} />
      </div>

      <div className="mt-4 flex-1">
        {isDate && column.min_date ? (
          <div className="text-xs text-fg-muted">
            <span className="text-fg">{formatDate(column.min_date)}</span>
            <span className="mx-1.5 text-fg-faint">→</span>
            <span className="text-fg">{formatDate(column.max_date)}</span>
            {column.date_range_days != null ? (
              <span className="ml-2 text-fg-subtle">{pluralize(column.date_range_days, "day")}</span>
            ) : null}
          </div>
        ) : isNumeric ? (
          <RangeStrip column={column} />
        ) : (
          <TopValues column={column} />
        )}
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border pt-3 text-2xs text-fg-subtle">
        <span>
          <span className="tabular text-fg-muted">{formatNumber(column.distinct_count)}</span> distinct
        </span>
        {isNumeric && column.mean !== null ? (
          <span>
            mean <span className="font-mono text-fg-muted">{formatCompact(column.mean)}</span>
          </span>
        ) : null}
        {column.outlier_count ? (
          <span className="text-warning">{pluralize(column.outlier_count, "outlier")}</span>
        ) : null}
        {semantic?.is_identifier ? <Badge>Identifier</Badge> : null}
        {semantic?.is_potential_target ? <Badge tone="info">Likely metric</Badge> : null}
      </div>
    </div>
  );
}

function WarningRow({ warning }: { warning: QualityWarning }) {
  return (
    <li className="flex gap-3 px-4 py-3">
      <span className="mt-px">{severityIcon[warning.severity]}</span>
      <div className="min-w-0 flex-1">
        <p className="text-[13px] text-fg">
          {/* "*" marks a dataset-wide issue; a bare asterisk reads as a glitch. */}
          {warning.column === "*" ? (
            <span className="font-medium">Whole dataset</span>
          ) : (
            <span className="font-mono text-[12.5px] font-medium">{warning.column}</span>
          )}
          <span className="mx-1.5 text-fg-faint">·</span>
          {warning.message}
        </p>
      </div>
      {warning.affected_rows ? (
        <span className="tabular shrink-0 text-xs text-fg-subtle">
          {pluralize(warning.affected_rows, "row")}
        </span>
      ) : null}
    </li>
  );
}

type Filter = "all" | "numeric" | "categorical" | "datetime";

export default function ProfileView() {
  const { datasetId = "" } = useParams();
  const { data, isLoading, error } = useDatasetProfile(datasetId);
  const [filter, setFilter] = useState<Filter>("all");

  const semanticByName = useMemo(
    () => new Map(data?.semantic_schema.columns?.map((c) => [c.name, c]) ?? []),
    [data],
  );

  if (error) return <QueryErrorState error={error} entity="dataset" />;
  if (isLoading || !data) {
    return (
      <div className="mx-auto max-w-6xl space-y-6 px-6 py-8 lg:px-10">
        <Skeleton className="h-20 rounded-xl" />
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-44 rounded-xl" />
          ))}
        </div>
      </div>
    );
  }

  const profile = data.profile;
  const missingCells = profile.columns.reduce((sum, c) => sum + c.null_count, 0);
  const totalCells = profile.row_count * profile.column_count || 1;
  const warnings = [...profile.warnings].sort(
    (a, b) => severityOrder[a.severity] - severityOrder[b.severity],
  );
  const columns = profile.columns.filter((c) => {
    if (filter === "all") return true;
    if (filter === "datetime")
      return c.inferred_type === "datetime" || semanticByName.get(c.name)?.semantic_type === "datetime";
    if (filter === "numeric") return c.inferred_type === "numeric";
    return c.inferred_type === "categorical" || c.inferred_type === "text" || c.inferred_type === "boolean";
  });

  return (
    <div className="mx-auto max-w-6xl px-6 py-8 lg:px-10">
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border shadow-sm md:grid-cols-5">
        <Kpi label="Rows" value={formatNumber(profile.row_count)} />
        <Kpi label="Columns" value={formatNumber(profile.column_count)} />
        <Kpi
          label="Missing cells"
          value={formatNumber(missingCells)}
          hint={`${((missingCells / totalCells) * 100).toFixed(2)}% of all cells`}
        />
        <Kpi label="Duplicate rows" value={formatNumber(profile.duplicate_row_count)} />
        <Kpi label="In memory" value={formatBytes(profile.memory_bytes)} />
      </div>

      <section className="mt-10">
        <h2 className="mb-3 text-[13px] font-semibold text-fg">Data quality</h2>
        {warnings.length ? (
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
            {warnings.map((warning, index) => (
              <WarningRow key={`${warning.column}-${warning.issue}-${index}`} warning={warning} />
            ))}
          </ul>
        ) : (
          <div className="flex items-center gap-2.5 rounded-xl border border-border bg-surface px-4 py-3 text-[13px] text-fg-muted shadow-sm">
            <CircleCheck className="size-4 text-good" />
            No data-quality issues found.
          </div>
        )}
      </section>

      <section className="mt-10">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-[13px] font-semibold text-fg">Columns</h2>
          <Segmented
            value={filter}
            onChange={setFilter}
            aria-label="Filter columns"
            options={[
              { value: "all", label: "All" },
              { value: "numeric", label: "Numeric" },
              { value: "categorical", label: "Text" },
              { value: "datetime", label: "Dates" },
            ]}
          />
        </div>
        {columns.length ? (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {columns.map((column) => (
              <ColumnCard key={column.name} column={column} semantic={semanticByName.get(column.name)} />
            ))}
          </div>
        ) : (
          <p className="rounded-xl border border-dashed border-border-strong px-4 py-8 text-center text-[13px] text-fg-subtle">
            No columns of this type.
          </p>
        )}
      </section>
    </div>
  );
}
