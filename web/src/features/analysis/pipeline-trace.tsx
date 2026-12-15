import { Check, RotateCcw } from "lucide-react";
import type { ReactNode } from "react";

import { providerName } from "@/app/engine";
import { SqlBlock } from "@/components/sql-block";
import type { Analysis } from "@/lib/api/types";
import { formatDuration, formatNumber, humanize } from "@/lib/format";

const INTENT_LABELS: Record<string, string> = {
  aggregation: "Aggregate a metric",
  ranking: "Rank groups by a metric",
  grouped_comparison: "Compare groups",
  trend: "Trend over time",
  percentage_change: "Change between periods",
  descriptive_stats: "Describe a column",
  missing_data: "Find missing values",
  duplicate_analysis: "Find duplicate rows",
  trend_by_dimension: "Trend per group",
  anomaly_detection: "Detect anomalies",
};

function Chip({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className="inline-flex h-6 items-center gap-1.5 rounded-md border border-border bg-surface px-2 text-xs">
      <span className="text-fg-subtle">{label}</span>
      <span className="font-mono text-[11.5px] text-fg">{children}</span>
    </span>
  );
}

function Step({
  title,
  meta,
  children,
  last,
}: {
  title: string;
  meta?: ReactNode;
  children?: ReactNode;
  last?: boolean;
}) {
  return (
    <li className="relative pb-5 pl-7 last:pb-0">
      {!last ? <span className="absolute top-5 bottom-0 left-[9px] w-px bg-border" aria-hidden /> : null}
      <span className="absolute top-0.5 left-0 grid size-[19px] place-items-center rounded-full border border-border bg-surface text-good">
        <Check className="size-3" strokeWidth={2.5} />
      </span>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="text-[13px] font-medium text-fg">{title}</span>
        {meta ? <span className="tabular text-xs text-fg-subtle">{meta}</span> : null}
      </div>
      {children ? <div className="mt-2">{children}</div> : null}
    </li>
  );
}

export function PipelineTrace({ analysis }: { analysis: Analysis }) {
  const plan = analysis.plan;
  const profileOnly = !analysis.sql;
  const engine =
    analysis.llm_provider === "mock" ? "deterministic engine" : providerName(analysis.llm_provider);

  return (
    <ol className="pt-1">
      <Step title="Scope check" meta="No model call">
        <p className="text-xs text-fg-muted">
          The question references this dataset and asks for read-only analysis, so it was allowed to proceed.
        </p>
      </Step>

      {plan ? (
        <Step title="Structured plan" meta={`by ${engine}`}>
          <div className="flex flex-wrap gap-1.5">
            <Chip label="Intent">{INTENT_LABELS[plan.intent] ?? humanize(plan.intent)}</Chip>
            {plan.metric_column ? (
              <Chip label="Metric">
                {plan.aggregation
                  ? `${plan.aggregation.toUpperCase()}(${plan.metric_column})`
                  : plan.metric_column}
              </Chip>
            ) : null}
            {plan.dimension_column ? <Chip label="Group by">{plan.dimension_column}</Chip> : null}
            {plan.date_column &&
            ["trend", "trend_by_dimension", "percentage_change"].includes(plan.intent) ? (
              <Chip label="Time">
                {plan.date_column} · {plan.time_granularity}
              </Chip>
            ) : null}
            {plan.filters.map((filter, index) => (
              <Chip key={index} label="Filter">
                {filter.column} {filter.op} {filter.value}
              </Chip>
            ))}
            {plan.sort_direction ? <Chip label="Sort">{plan.sort_direction}</Chip> : null}
            {plan.limit ? <Chip label="Limit">{plan.limit}</Chip> : null}
          </div>
        </Step>
      ) : null}

      {profileOnly ? (
        <Step title="Answered from the data profile" last>
          <p className="text-xs text-fg-muted">
            This is computed when the file is uploaded, so no query was needed.
          </p>
        </Step>
      ) : (
        <>
          <Step
            title="SQL generated and validated"
            meta={analysis.timings.llm_ms ? formatDuration(analysis.timings.llm_ms) : undefined}
          >
            <p className="mb-2 text-xs text-fg-muted">
              Checked in code before execution: a single read-only <span className="font-mono">SELECT</span>,
              against known tables and columns only, with a row cap.
            </p>
            {analysis.correction_history.length ? (
              <div className="space-y-2">
                {analysis.correction_history.map((attempt) => (
                  <div
                    key={attempt.attempt}
                    className="rounded-lg border border-warning/30 bg-warning-bg p-2.5"
                  >
                    <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-warning">
                      <RotateCcw className="size-3" />
                      Attempt {attempt.attempt} failed — repaired automatically
                    </div>
                    <p className="mb-2 font-mono text-[11.5px] break-words text-fg-muted">{attempt.error}</p>
                    {attempt.sql ? <SqlBlock sql={attempt.sql} label="Rejected SQL" /> : null}
                  </div>
                ))}
              </div>
            ) : null}
          </Step>
          <Step
            title="Executed"
            meta={`${formatNumber(analysis.row_count)} ${analysis.row_count === 1 ? "row" : "rows"} · ${formatDuration(analysis.timings.sql_ms)}`}
          />
          <Step title="Insight written from the result" last>
            <p className="text-xs text-fg-muted">
              The narrative may only use figures present in the returned rows and computed metrics.
            </p>
          </Step>
        </>
      )}
    </ol>
  );
}
