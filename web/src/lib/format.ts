const integer = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });

export function isNumeric(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/** Full-precision human number: 486,026.93 · 3,126 · 0.42 */
export function formatNumber(value: unknown): string {
  if (!isNumeric(value)) return value === null || value === undefined ? "—" : String(value);
  if (Number.isInteger(value)) return integer.format(value);
  const abs = Math.abs(value);
  if (abs > 0 && abs < 0.01) return value.toPrecision(2);
  return decimal.format(value);
}

const fixedFormats = new Map<number, Intl.NumberFormat>();

/**
 * Decimal places that line a numeric column up: 0 for whole numbers, else the
 * most any value uses (max 2), so 1,341.30 sits above 1,634.82. `null` means
 * the column holds tiny values that need significant figures instead.
 */
export function columnFractionDigits(values: number[]): number | null {
  let digits = 0;
  for (const value of values) {
    if (Number.isInteger(value)) continue;
    const abs = Math.abs(value);
    if (abs > 0 && abs < 0.01) return null;
    digits = Math.max(digits, Math.abs(value * 10 - Math.round(value * 10)) < 1e-9 ? 1 : 2);
  }
  return digits;
}

/** A number with exactly `digits` decimals, for aligned table columns. */
export function formatFixed(value: number, digits: number): string {
  let format = fixedFormats.get(digits);
  if (!format) {
    format = new Intl.NumberFormat("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    fixedFormats.set(digits, format);
  }
  return format.format(value);
}

/** Short number for tiles and axes: 486K · 1.2M · 950 */
export function formatCompact(value: unknown): string {
  if (!isNumeric(value)) return formatNumber(value);
  if (Math.abs(value) < 10_000) return formatNumber(Math.round(value * 100) / 100);
  return compact.format(value);
}

/** `ratio` is 0–1 unless `isPercentPoints` is set (value already in 0–100). */
export function formatPercent(value: number, isPercentPoints = false): string {
  return percent.format(isPercentPoints ? value / 100 : value);
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** exponent;
  return `${exponent === 0 ? value : value.toFixed(value < 10 ? 1 : 0)} ${units[exponent]}`;
}

export function formatDuration(ms: number): string {
  if (ms < 1) return "<1 ms";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`;
}

export function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m`;
  return `${Math.floor(seconds)}s`;
}

const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const absolute = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" });
const absoluteTime = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

export function formatRelative(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  const seconds = Math.round((date.getTime() - Date.now()) / 1000);
  const abs = Math.abs(seconds);
  if (abs < 45) return "just now";
  if (abs < 3600) return relative.format(Math.round(seconds / 60), "minute");
  if (abs < 86400) return relative.format(Math.round(seconds / 3600), "hour");
  if (abs < 86400 * 7) return relative.format(Math.round(seconds / 86400), "day");
  return absolute.format(date);
}

export function formatDate(iso: string | null | undefined): string {
  return iso ? absolute.format(new Date(iso)) : "—";
}

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? absoluteTime.format(new Date(iso)) : "—";
}

/** `product_category` → "Product category", `totalRevenue` → "Total revenue". */
export function humanize(identifier: string): string {
  const words = identifier
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_\-.]+/g, " ")
    .trim()
    .toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function pluralize(count: number, singular: string, plural = `${singular}s`): string {
  return `${formatNumber(count)} ${count === 1 ? singular : plural}`;
}

/** Strip the extension from a filename for display. */
export function datasetName(filename: string): string {
  return filename.replace(/\.(csv|tsv|xlsx|xls|zip)$/i, "");
}
