import { CircleCheck, CircleX } from "lucide-react";

import { engineLabel, providerName } from "@/app/engine";
import { Page, PageHeader, SectionTitle } from "@/components/page";
import { Skeleton } from "@/components/ui/skeleton";
import { useHealth, useMetrics } from "@/lib/api/hooks";
import { cn } from "@/lib/cn";
import { formatDuration, formatNumber, formatPercent, formatUptime, pluralize } from "@/lib/format";

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 px-4 py-3">
      <dt className="text-[13px] text-fg-muted">{label}</dt>
      <dd className="text-right text-[13px] text-fg">{value}</dd>
    </div>
  );
}

function Figure({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="bg-surface px-4 py-3.5">
      <div className="text-xs text-fg-subtle">{label}</div>
      <div className="mt-1 text-xl font-semibold tracking-[-0.02em] text-fg">{value}</div>
      {hint ? <div className="mt-0.5 text-xs text-fg-subtle">{hint}</div> : null}
    </div>
  );
}

const statusTone: Record<string, string> = {
  "2": "var(--good)",
  "3": "var(--info)",
  "4": "var(--warning)",
  "5": "var(--critical)",
};

export default function StatusPage() {
  const health = useHealth();
  const metrics = useMetrics();
  const h = health.data;
  const m = metrics.data;

  const codes = Object.entries(m?.status_codes ?? {}).sort(([a], [b]) => a.localeCompare(b));
  // 4xx responses are the client's mistakes (a bad upload, a missing page),
  // not the service failing, so the headline rate counts 5xx only.
  const serverErrors = codes.reduce((sum, [code, count]) => (code.startsWith("5") ? sum + count : sum), 0);
  const codeTotal = codes.reduce((sum, [, n]) => sum + n, 0) || 1;
  const endpoints = Object.entries(m?.requests_by_endpoint ?? {})
    .sort((a, b) => b[1] - a[1])
    .slice(0, 12);

  return (
    <Page className="max-w-4xl">
      <PageHeader
        title="System status"
        description="Live health of this Veridex instance. Metrics are in-process and reset when the server restarts."
      />

      <div
        className={cn(
          "mb-10 flex items-center gap-3 rounded-xl border px-4 py-3.5",
          health.isError ? "border-critical/30 bg-critical-bg" : "border-border bg-surface shadow-sm",
        )}
      >
        {health.isError ? (
          <CircleX className="size-5 text-critical" />
        ) : (
          <CircleCheck className={cn("size-5", h ? "text-good" : "text-fg-faint")} />
        )}
        <div>
          <p className="text-[13px] font-medium text-fg">
            {health.isError ? "The API is unreachable" : h ? "All systems operational" : "Checking…"}
          </p>
          <p className="text-xs text-fg-subtle">
            {health.isError
              ? "Start the server with `make dev` (or `uvicorn app.api.main:app`)."
              : h
                ? `${engineLabel(h)} · v${h.version}`
                : " "}
          </p>
        </div>
      </div>

      <section>
        <SectionTitle>Configuration</SectionTitle>
        {h ? (
          <dl className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
            <Row
              label="Language model"
              value={
                h.llm_provider === "mock" ? "Deterministic offline engine" : providerName(h.llm_provider)
              }
            />
            {h.llm_model ? (
              <Row label="Model" value={<span className="font-mono text-xs">{h.llm_model}</span>} />
            ) : null}
            <Row
              label="Query engine"
              value={<span className="font-mono text-xs">{h.database_backend}</span>}
            />
            <Row
              label="Object storage"
              value={h.storage_backend === "s3" ? "Amazon S3" : "Local filesystem"}
            />
            <Row
              label="Mode"
              value={
                h.ephemeral_storage ? "Public demo · temporary storage" : h.local_mode ? "Local" : "Cloud"
              }
            />
            <Row label="Version" value={<span className="font-mono text-xs">{h.version}</span>} />
          </dl>
        ) : (
          <Skeleton className="h-60 rounded-xl" />
        )}
      </section>

      <section className="mt-10">
        <SectionTitle>Traffic</SectionTitle>
        {m ? (
          <>
            <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border shadow-sm md:grid-cols-4">
              <Figure
                label="Requests"
                value={formatNumber(m.total_requests)}
                hint={`over ${formatUptime(m.uptime_seconds)}`}
              />
              <Figure
                label="Server errors"
                value={formatPercent(m.total_requests ? serverErrors / m.total_requests : 0)}
                hint={pluralize(serverErrors, "5xx response")}
              />
              <Figure
                label="Median latency"
                value={formatDuration(m.latency_ms.p50)}
                hint={`p90 ${formatDuration(m.latency_ms.p90)}`}
              />
              <Figure
                label="SQL repairs"
                value={formatNumber(m.sql_repair_count)}
                hint="self-corrected queries"
              />
            </div>

            {codes.length ? (
              <div className="mt-4 rounded-xl border border-border bg-surface p-4 shadow-sm">
                <div className="mb-2.5 text-xs text-fg-subtle">Responses by status</div>
                <div className="flex h-2 gap-0.5 overflow-hidden rounded-full">
                  {codes.map(([code, count]) => (
                    <div
                      key={code}
                      style={{
                        width: `${(count / codeTotal) * 100}%`,
                        background: statusTone[code[0]!] ?? "var(--fg-faint)",
                      }}
                      title={`${code}: ${count}`}
                    />
                  ))}
                </div>
                <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
                  {codes.map(([code, count]) => (
                    <li key={code} className="flex items-center gap-1.5 text-xs text-fg-muted">
                      <span
                        className="size-2 rounded-sm"
                        style={{ background: statusTone[code[0]!] ?? "var(--fg-faint)" }}
                      />
                      <span className="font-mono">{code}</span>
                      <span className="tabular text-fg-subtle">{formatNumber(count)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {endpoints.length ? (
              <div className="mt-4 overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
                <table className="w-full text-[13px]">
                  <thead>
                    <tr className="border-b border-border bg-surface-2/50 text-xs text-fg-subtle">
                      <th className="px-4 py-2 text-left font-medium">Endpoint</th>
                      <th className="px-4 py-2 text-right font-medium">Requests</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {endpoints.map(([endpoint, count]) => (
                      <tr key={endpoint}>
                        <td className="truncate px-4 py-2 font-mono text-xs text-fg">{endpoint}</td>
                        <td className="tabular px-4 py-2 text-right text-fg-muted">{formatNumber(count)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </>
        ) : (
          <Skeleton className="h-28 rounded-xl" />
        )}
      </section>
    </Page>
  );
}
