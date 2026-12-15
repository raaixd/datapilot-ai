import { useMemo } from "react";

import { cn } from "@/lib/cn";
import { formatSql, tokenizeSql, type SqlTokenType } from "@/lib/sql";

import { CopyButton } from "./copy-button";

const tokenClass: Record<SqlTokenType, string> = {
  keyword: "text-[#7c3aed] dark:text-[#b4a1f5] font-medium",
  function: "text-[#0f766e] dark:text-[#5eead4]",
  string: "text-[#b45309] dark:text-[#f5b971]",
  identifier: "text-fg",
  number: "text-[#1d4ed8] dark:text-[#7cb3f5]",
  comment: "text-fg-subtle italic",
  operator: "text-fg-subtle",
  text: "",
};

export function SqlBlock({
  sql,
  className,
  label = "SQL",
}: {
  sql: string;
  className?: string;
  label?: string;
}) {
  const formatted = useMemo(() => formatSql(sql), [sql]);
  const tokens = useMemo(() => tokenizeSql(formatted), [formatted]);

  return (
    <div
      className={cn(
        "group relative overflow-hidden rounded-lg border border-border bg-surface-2/60",
        className,
      )}
    >
      <div className="flex h-8 items-center justify-between border-b border-border pr-1 pl-3">
        <span className="text-2xs font-medium tracking-wide text-fg-subtle uppercase">{label}</span>
        <CopyButton value={formatted} label="Copy SQL" />
      </div>
      <pre className="overflow-x-auto px-3.5 py-3 text-[12.5px] leading-[1.7]">
        <code>
          {tokens.map((token, index) => (
            <span key={index} className={tokenClass[token.type]}>
              {token.value}
            </span>
          ))}
        </code>
      </pre>
    </div>
  );
}
