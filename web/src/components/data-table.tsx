import { ArrowDown, ArrowUp } from "lucide-react";
import { useMemo, useState } from "react";

import { cn } from "@/lib/cn";
import { columnFractionDigits, formatFixed, formatNumber, isNumeric } from "@/lib/format";

type Row = Record<string, unknown>;

function compare(a: unknown, b: unknown): number {
  if (a === b) return 0;
  if (a === null || a === undefined) return 1;
  if (b === null || b === undefined) return -1;
  if (isNumeric(a) && isNumeric(b)) return a - b;
  return String(a).localeCompare(String(b), undefined, { numeric: true });
}

function formatCell(value: number, digits: number | null | undefined): string {
  return digits === null || digits === undefined ? formatNumber(value) : formatFixed(value, digits);
}

export function DataTable({
  columns,
  rows,
  className,
  maxHeight = 360,
  sortable = true,
  rowOffset = 0,
  showIndex = false,
}: {
  columns: string[];
  rows: Row[];
  className?: string;
  maxHeight?: number | string;
  sortable?: boolean;
  rowOffset?: number;
  showIndex?: boolean;
}) {
  const [sort, setSort] = useState<{ column: string; dir: 1 | -1 } | null>(null);

  // Numeric columns, mapped to the decimal places that keep them aligned.
  const numericColumns = useMemo(() => {
    const digits = new Map<string, number | null>();
    for (const column of columns) {
      const values = rows.map((row) => row[column]).filter((v) => v !== null && v !== undefined);
      if (values.length > 0 && values.every(isNumeric)) digits.set(column, columnFractionDigits(values));
    }
    return digits;
  }, [columns, rows]);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    return [...rows].sort((a, b) => compare(a[sort.column], b[sort.column]) * sort.dir);
  }, [rows, sort]);

  const toggleSort = (column: string) => {
    if (!sortable) return;
    setSort((current) => {
      if (!current || current.column !== column) return { column, dir: numericColumns.has(column) ? -1 : 1 };
      if (current.dir === (numericColumns.has(column) ? -1 : 1))
        return { column, dir: current.dir === 1 ? -1 : 1 };
      return null;
    });
  };

  return (
    <div className={cn("overflow-auto rounded-lg border border-border", className)} style={{ maxHeight }}>
      <table className="w-full border-separate border-spacing-0 text-[12.5px]">
        <thead>
          <tr>
            {showIndex ? (
              <th className="sticky top-0 z-10 w-12 border-b border-border bg-surface-2 px-3 py-2 text-right font-medium text-fg-faint" />
            ) : null}
            {columns.map((column) => {
              const active = sort?.column === column;
              const numeric = numericColumns.has(column);
              return (
                <th
                  key={column}
                  scope="col"
                  aria-sort={active ? (sort.dir === 1 ? "ascending" : "descending") : undefined}
                  className={cn(
                    "sticky top-0 z-10 border-b border-border bg-surface-2 px-3 py-0 font-medium whitespace-nowrap text-fg-muted",
                    numeric ? "text-right" : "text-left",
                  )}
                >
                  <button
                    type="button"
                    disabled={!sortable}
                    onClick={() => toggleSort(column)}
                    className={cn(
                      "inline-flex h-8 cursor-pointer items-center gap-1 font-mono text-xs transition-colors hover:text-fg disabled:cursor-default",
                      numeric && "flex-row-reverse",
                      active && "text-fg",
                    )}
                  >
                    {column}
                    {active ? (
                      sort.dir === 1 ? (
                        <ArrowUp className="size-3" />
                      ) : (
                        <ArrowDown className="size-3" />
                      )
                    ) : (
                      <span className="size-3" />
                    )}
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((row, index) => (
            <tr key={index} className="transition-colors hover:bg-surface-2/70">
              {showIndex ? (
                <td className="tabular border-b border-border px-3 py-1.5 text-right font-mono text-2xs text-fg-subtle">
                  {rowOffset + index + 1}
                </td>
              ) : null}
              {columns.map((column) => {
                const value = row[column];
                const numeric = numericColumns.has(column);
                const empty = value === null || value === undefined || value === "";
                return (
                  <td
                    key={column}
                    className={cn(
                      "max-w-80 truncate border-b border-border px-3 py-1.5 whitespace-nowrap",
                      numeric ? "tabular text-right font-mono" : "text-fg",
                      empty && "text-fg-subtle",
                    )}
                    title={empty ? undefined : String(value)}
                  >
                    {empty
                      ? "null"
                      : numeric
                        ? formatCell(value as number, numericColumns.get(column))
                        : String(value)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
