import { useId, useMemo, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { ChartSpec } from "@/lib/api/types";
import { cn } from "@/lib/cn";
import { columnFractionDigits, formatFixed, formatNumber, humanize, isNumeric } from "@/lib/format";

type Row = Record<string, unknown>;

/** Fixed categorical order — validated for CVD separation in both themes. Never cycled. */
const SERIES = Array.from({ length: 8 }, (_, i) => `var(--series-${i + 1})`);
const MAX_SERIES = SERIES.length;
const MAX_BARS = 30;

function toNumber(value: unknown): number | null {
  if (isNumeric(value)) return value;
  if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value)))
    return Number(value);
  return null;
}

const axisFormat = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });

/** Axis ticks use one notation throughout ("9K", "18K"), never a mix. */
function axisTick(value: number): string {
  return Math.abs(value) >= 1000 ? axisFormat.format(value) : formatNumber(value);
}

/**
 * Round axis ticks on a 1 · 2 · 2.5 · 5 step (0, 5K, 10K, 15K), not the
 * 3.5K / 10.5K steps the charting library lands on by default.
 */
function niceTicks(min: number, max: number, target = 4): number[] {
  const lo = Math.min(0, min);
  const hi = Math.max(0, max);
  if (hi === lo) return [lo, lo + 1];
  const rough = (hi - lo) / target;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= rough) ?? rough;
  const start = Math.floor(lo / step) * step;
  const end = Math.ceil(hi / step) * step;
  const ticks: number[] = [];
  for (let t = start; t <= end + step / 2; t += step) ticks.push(Number(t.toPrecision(12)));
  return ticks;
}

/** One number of decimals for a set of values, so a column of figures lines up. */
function alignedFormatter(values: number[]): (value: number) => string {
  const digits = columnFractionDigits(values);
  return (value) => (digits === null ? formatNumber(value) : formatFixed(value, digits));
}

/** Bar value labels share one notation: never "116K" beside "117.9K" or "5,035.14". */
function barLabelFormatter(values: number[]): (value: number) => string {
  const largest = Math.max(...values.map(Math.abs));
  if (largest < 10_000) return alignedFormatter(values);
  const compact = new Intl.NumberFormat("en-US", {
    notation: "compact",
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
  return (value) => compact.format(value);
}

/* -------------------------------------------------------------- bar chart */

/**
 * Horizontal bar list for categorical comparisons: label · bar · value. Plain
 * HTML so long category names wrap gracefully and every bar is a real,
 * hoverable, focusable element.
 */
export function BarList({
  rows,
  spec,
  additive = true,
}: {
  rows: Row[];
  spec: ChartSpec;
  /** False for averages, minimums and the like, where "% of total" means nothing. */
  additive?: boolean;
}) {
  const id = useId();
  const [hovered, setHovered] = useState<number | null>(null);
  const data = useMemo(
    () =>
      rows
        .map((row) => ({ label: String(row[spec.x] ?? "—"), value: toNumber(row[spec.y]) }))
        .filter((d): d is { label: string; value: number } => d.value !== null)
        .slice(0, MAX_BARS),
    [rows, spec.x, spec.y],
  );

  const label = useMemo(() => barLabelFormatter(data.map((d) => d.value)), [data]);
  const min = Math.min(0, ...data.map((d) => d.value));
  const max = Math.max(0, ...data.map((d) => d.value));
  const span = max - min || 1;
  const zero = ((0 - min) / span) * 100;
  const total = data.reduce((sum, d) => sum + Math.max(0, d.value), 0);

  return (
    // One tab stop for the whole chart; arrow keys walk the bars.
    <div
      className="-mx-1 rounded-lg px-1 py-1 outline-none focus-visible:ring-2 focus-visible:ring-ring"
      role="list"
      tabIndex={0}
      aria-label={`${humanize(spec.y)} by ${humanize(spec.x)}`}
      aria-activedescendant={hovered === null ? undefined : `${id}-bar-${hovered}`}
      onFocus={(event) => {
        if (event.target === event.currentTarget && hovered === null) setHovered(0);
      }}
      onBlur={() => setHovered(null)}
      onKeyDown={(event) => {
        const last = data.length - 1;
        const current = hovered ?? -1;
        const next =
          event.key === "ArrowDown" || event.key === "ArrowRight"
            ? Math.min(last, current + 1)
            : event.key === "ArrowUp" || event.key === "ArrowLeft"
              ? Math.max(0, current - 1)
              : event.key === "Home"
                ? 0
                : event.key === "End"
                  ? last
                  : null;
        if (next === null) return;
        event.preventDefault();
        setHovered(next);
      }}
    >
      {data.map((d, index) => {
        const width = (Math.abs(d.value) / span) * 100;
        const left = d.value >= 0 ? zero : zero - width;
        const active = hovered === index;
        return (
          <div
            key={`${d.label}-${index}`}
            id={`${id}-bar-${index}`}
            role="listitem"
            aria-label={`${d.label}: ${formatNumber(d.value)}`}
            onMouseEnter={() => setHovered(index)}
            onMouseLeave={() => setHovered(null)}
            className="group relative grid grid-cols-[minmax(84px,30%)_1fr] items-center gap-3 rounded-md py-[3px]"
          >
            <div
              className={cn(
                "truncate text-right text-xs transition-colors",
                active ? "text-fg" : "text-fg-muted",
              )}
              title={d.label}
            >
              {d.label}
            </div>
            {/* Reserve gutters so value labels never spill past the card edge. */}
            <div className={cn("relative flex h-6 items-center pr-16", min < 0 && "pl-16")}>
              <div className="relative h-full flex-1">
                <div
                  className="absolute inset-y-0 w-px bg-[var(--chart-axis)]"
                  style={{ left: `${zero}%` }}
                />
                <div
                  className="absolute top-1/2 h-[18px] -translate-y-1/2 transition-[opacity,width] duration-500 ease-out"
                  style={{
                    left: `${left}%`,
                    width: `max(${width}%, 2px)`,
                    background: SERIES[0],
                    borderRadius: d.value >= 0 ? "0 4px 4px 0" : "4px 0 0 4px",
                    opacity: hovered === null || active ? 1 : 0.45,
                  }}
                />
                <span
                  className="tabular absolute top-1/2 -translate-y-1/2 pl-2 font-mono text-2xs whitespace-nowrap text-fg-muted"
                  style={
                    d.value >= 0 ? { left: `${left + width}%` } : { right: `${100 - left}%`, paddingRight: 8 }
                  }
                >
                  {label(d.value)}
                </span>
              </div>
            </div>
            {active ? (
              <div className="pointer-events-none absolute top-full left-[30%] z-10 mt-1 animate-fade-in rounded-lg border border-border bg-surface px-3 py-2 text-xs shadow-lg">
                <div className="font-medium text-fg">{d.label}</div>
                <div className="mt-1 flex items-center gap-2 text-fg-muted">
                  <span className="size-2 rounded-sm" style={{ background: SERIES[0] }} />
                  {humanize(spec.y)}
                  <span className="tabular ml-3 font-mono text-fg">{formatNumber(d.value)}</span>
                </div>
                {additive && total > 0 && d.value > 0 ? (
                  <div className="mt-0.5 text-fg-subtle">
                    {((d.value / total) * 100).toFixed(1)}% of total
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        );
      })}
      {rows.length > MAX_BARS ? (
        <p className="mt-2 text-xs text-fg-subtle">
          Showing the first {MAX_BARS} of {rows.length} rows — see the table for all of them.
        </p>
      ) : null}
    </div>
  );
}

/* ------------------------------------------------------------- line chart */

interface TooltipEntry {
  dataKey?: string | number;
  value?: unknown;
  color?: string;
  name?: string | number;
}

function LineTooltip({
  active,
  payload,
  label,
  seriesLabel,
}: {
  active?: boolean;
  payload?: readonly TooltipEntry[];
  label?: string | number;
  seriesLabel: (key: string) => string;
}) {
  if (!active || !payload?.length) return null;
  // Largest first, so the tooltip reads in the same order as the lines at this point.
  const entries = payload
    .filter((p) => p.dataKey !== "__area")
    .sort((a, b) => (toNumber(b.value) ?? -Infinity) - (toNumber(a.value) ?? -Infinity));
  const format = alignedFormatter(
    entries.map((e) => toNumber(e.value)).filter((v): v is number => v !== null),
  );
  return (
    <div className="min-w-36 rounded-lg border border-border bg-surface px-3 py-2 text-xs shadow-lg">
      <div className="mb-1 font-medium text-fg">{label}</div>
      {entries.map((entry) => (
        <div key={String(entry.dataKey)} className="flex items-center gap-2 py-0.5 text-fg-muted">
          <span className="h-0.5 w-3 rounded-full" style={{ background: entry.color }} />
          <span className="truncate">{seriesLabel(String(entry.dataKey))}</span>
          <span className="tabular ml-auto pl-3 font-mono text-fg">
            {isNumeric(entry.value) ? format(entry.value) : formatNumber(entry.value)}
          </span>
        </div>
      ))}
    </div>
  );
}

export function TrendChart({ rows, spec, height = 260 }: { rows: Row[]; spec: ChartSpec; height?: number }) {
  const { data, keys } = useMemo(() => {
    if (!spec.series) {
      const points = rows
        .map((row) => ({ x: String(row[spec.x] ?? ""), [spec.y]: toNumber(row[spec.y]) }))
        .filter((p) => p[spec.y] !== null);
      return { data: points.map((p) => ({ ...p, __area: p[spec.y] })), keys: [spec.y] };
    }

    // Pivot long rows (x, series, y) into one object per x, keeping the
    // largest series by total so the palette never has to cycle.
    const totals = new Map<string, number>();
    const byX = new Map<string, Row>();
    for (const row of rows) {
      const x = String(row[spec.x] ?? "");
      const series = String(row[spec.series] ?? "—");
      const value = toNumber(row[spec.y]);
      if (value === null) continue;
      totals.set(series, (totals.get(series) ?? 0) + value);
      const point = byX.get(x) ?? { x };
      point[series] = value;
      byX.set(x, point);
    }
    const top = [...totals.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, MAX_SERIES)
      .map(([key]) => key);
    const points = [...byX.values()].sort((a, b) =>
      String(a.x).localeCompare(String(b.x), undefined, { numeric: true }),
    );
    return { data: points, keys: top };
  }, [rows, spec.series, spec.x, spec.y]);

  const ticks = useMemo(() => {
    const values = data
      .flatMap((point) => keys.map((key) => toNumber((point as Row)[key])))
      .filter((v): v is number => v !== null);
    return values.length ? niceTicks(Math.min(...values), Math.max(...values)) : undefined;
  }, [data, keys]);

  // Series missing periods inside their own range ("Unknown" with four
  // months of data) are drawn as dots and segments, never a smooth curve
  // across months that have no data.
  const gappy = useMemo(() => {
    const result = new Set<string>();
    for (const key of keys) {
      const present = data.map((point) => toNumber((point as Row)[key]) !== null);
      const first = present.indexOf(true);
      const last = present.lastIndexOf(true);
      if (first !== -1 && present.slice(first, last + 1).includes(false)) result.add(key);
    }
    return result;
  }, [data, keys]);

  const single = keys.length === 1;
  const seriesLabel = (key: string) => (spec.series ? key : humanize(key));
  const hiddenSeries = spec.series
    ? Math.max(0, new Set(rows.map((r) => String(r[spec.series!]))).size - keys.length)
    : 0;

  return (
    <div>
      {!single ? (
        <ul className="mb-3 flex flex-wrap gap-x-4 gap-y-1.5" aria-label="Legend">
          {keys.map((key, index) => (
            <li key={key} className="flex items-center gap-1.5 text-xs text-fg-muted">
              <span className="h-0.5 w-3 rounded-full" style={{ background: SERIES[index] }} />
              {key}
            </li>
          ))}
          {hiddenSeries ? (
            <li className="text-xs text-fg-subtle">+{hiddenSeries} more in the table</li>
          ) : null}
        </ul>
      ) : null}
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id="area-wash" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={SERIES[0]} stopOpacity={0.14} />
                <stop offset="100%" stopColor={SERIES[0]} stopOpacity={0.01} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
            <XAxis
              dataKey="x"
              tickLine={false}
              axisLine={{ stroke: "var(--chart-axis)" }}
              tick={{ fill: "var(--fg-subtle)", fontSize: 11 }}
              tickMargin={8}
              minTickGap={24}
            />
            <YAxis
              tickLine={false}
              axisLine={false}
              tick={{ fill: "var(--fg-subtle)", fontSize: 11, fontFamily: "var(--font-mono)" }}
              tickFormatter={axisTick}
              ticks={ticks}
              domain={ticks ? [ticks[0]!, ticks[ticks.length - 1]!] : undefined}
              interval={0}
              width={52}
            />
            <Tooltip
              cursor={{ stroke: "var(--chart-axis)", strokeWidth: 1 }}
              content={(props) => (
                <LineTooltip
                  active={props.active}
                  payload={props.payload as readonly TooltipEntry[] | undefined}
                  label={props.label as string | number | undefined}
                  seriesLabel={seriesLabel}
                />
              )}
            />
            {single ? (
              <Area
                dataKey="__area"
                type="monotone"
                stroke="none"
                fill="url(#area-wash)"
                isAnimationActive={false}
                activeDot={false}
              />
            ) : null}
            {keys.map((key, index) => (
              <Line
                key={key}
                dataKey={key}
                type="monotone"
                stroke={SERIES[index]}
                strokeWidth={2}
                strokeLinecap="round"
                strokeLinejoin="round"
                dot={gappy.has(key) ? { r: 2.5, strokeWidth: 0, fill: SERIES[index] } : false}
                connectNulls={!gappy.has(key)}
                activeDot={{ r: 4.5, strokeWidth: 2, stroke: "var(--surface)", fill: SERIES[index] }}
                animationDuration={600}
              />
            ))}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function AnalysisChart({
  rows,
  spec,
  additive,
}: {
  rows: Row[];
  spec: ChartSpec;
  additive?: boolean;
}) {
  return spec.type === "line" ? (
    <TrendChart rows={rows} spec={spec} />
  ) : (
    <BarList rows={rows} spec={spec} additive={additive} />
  );
}
