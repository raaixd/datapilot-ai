import type { Analysis } from "@/lib/api/types";
import { formatCompact, formatNumber, humanize, isNumeric } from "@/lib/format";

export interface Stat {
  label: string;
  value: string;
  /** Full-precision value for the tooltip / screen readers. */
  exact?: string;
  detail?: string;
  tone?: "up" | "down";
}

const HANDLED = new Set([
  "bottom_entry",
  "bottom_value",
  "first_period",
  "first_value",
  "last_period",
  "last_value",
  "overall_change_pct",
  "period_count",
  "row_count",
  "column_count",
  "total",
  "average",
  "min",
  "max",
  "top_entry",
  "top_value",
  "trend_direction",
  "period_over_period_change_pct",
  "no_data",
]);

function stat(label: string, value: unknown, detail?: string): Stat {
  return { label, value: formatCompact(value), exact: formatNumber(value), detail };
}

/** Signed percentage with a true minus sign, matching the narrative copy. */
function signedPercent(pct: number): string {
  const sign = pct > 0 ? "+" : pct < 0 ? "\u2212" : "";
  return `${sign}${Math.abs(pct).toFixed(1)}%`;
}

/** "Total revenue" for `revenue`, but never "Total total revenue". */
function totalLabel(metric: string): string {
  return /^(total|sum)\b/i.test(metric) ? metric.charAt(0).toUpperCase() + metric.slice(1) : "Total";
}

/** Turn the engine's metrics dict into at most four headline figures. */
export function deriveStats(analysis: Analysis): Stat[] {
  const m = analysis.metrics;
  const plan = analysis.plan;
  const metric = plan?.metric_alias ? humanize(plan.metric_alias) : "Value";
  const dimension =
    analysis.chart?.x && analysis.chart.x !== "period" ? humanize(analysis.chart.x).toLowerCase() : null;
  const stats: Stat[] = [];
  // When the label is just "Total", name the metric underneath instead.
  const metricDetail =
    totalLabel(metric) === "Total" && plan?.metric_alias ? metric.toLowerCase() : undefined;

  if (typeof m.trend_direction === "string" || isNumeric(m.overall_change_pct)) {
    if (isNumeric(m.overall_change_pct)) {
      const pct = m.overall_change_pct;
      stats.push({
        label: "Overall change",
        value: signedPercent(pct),
        detail: m.first_period && m.last_period ? `${m.first_period} → ${m.last_period}` : undefined,
        tone: pct >= 0 ? "up" : "down",
      });
    }
    if (m.top_entry !== undefined && isNumeric(m.top_value)) {
      stats.push({ ...stat("Peak", m.top_value), detail: String(m.top_entry) });
    }
    if (m.last_period !== undefined && isNumeric(m.last_value)) {
      const pop = isNumeric(m.period_over_period_change_pct) ? m.period_over_period_change_pct : null;
      stats.push({
        ...stat(pop === null ? "Latest" : `Latest · ${String(m.last_period)}`, m.last_value),
        detail: pop === null ? String(m.last_period) : `${signedPercent(pop)} vs prior`,
      });
    }
    if (isNumeric(m.total)) stats.push(stat(totalLabel(metric), m.total, metricDetail));
    return stats.slice(0, 4);
  }

  if (m.top_entry !== undefined && isNumeric(m.top_value)) {
    stats.push({ ...stat("Highest", m.top_value), detail: String(m.top_entry) });
    if (m.bottom_entry !== undefined && isNumeric(m.bottom_value) && m.bottom_entry !== m.top_entry) {
      stats.push({ ...stat("Lowest", m.bottom_value), detail: String(m.bottom_entry) });
    }
    if (isNumeric(m.total)) stats.push(stat(totalLabel(metric), m.total, metricDetail));
    if (isNumeric(m.average))
      stats.push(stat("Average", m.average, dimension ? `per ${dimension}` : undefined));
    return stats.slice(0, 4);
  }

  // Scalar answers and profile-derived metrics: show every remaining numeric key.
  for (const [key, value] of Object.entries(m)) {
    if (HANDLED.has(key) || !isNumeric(value)) continue;
    stats.push(stat(humanize(key), value));
  }
  if (!stats.length && isNumeric(m.total)) stats.push(stat(totalLabel(metric), m.total, metricDetail));
  return stats.slice(0, 4);
}
