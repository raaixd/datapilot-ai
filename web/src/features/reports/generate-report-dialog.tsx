import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/dialog";
import { Input, Label } from "@/components/ui/input";
import { ApiError } from "@/lib/api/client";
import { useAnalyses, useCreateReport } from "@/lib/api/hooks";
import type { Dataset } from "@/lib/api/types";
import { datasetName } from "@/lib/format";

export function GenerateReportDialog({
  dataset,
  open,
  onOpenChange,
}: {
  dataset: Dataset;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-w-lg"
        title="Compile a report"
        description="A shareable brief: dataset overview, data quality, and the findings you choose — each with the SQL behind it."
      >
        {/* Mounted only while open, so its state starts fresh every time. */}
        <ReportForm dataset={dataset} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ReportForm({ dataset, onDone }: { dataset: Dataset; onDone: () => void }) {
  const navigate = useNavigate();
  const { data: analyses } = useAnalyses(dataset.id);
  const createReport = useCreateReport(dataset.project_id);
  const completed = (analyses ?? []).filter((a) => a.status === "completed");

  const [title, setTitle] = useState(`${datasetName(dataset.filename)} — analysis brief`);
  // null until the user changes the selection: "every completed finding",
  // which stays correct when the analyses arrive after the dialog opens.
  const [picked, setSelected] = useState<Set<string> | null>(null);
  const selected = picked ?? new Set(completed.map((a) => a.id));

  const toggle = (id: string) =>
    setSelected((current) => {
      const next = new Set(current ?? completed.map((a) => a.id));
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <form
      onSubmit={async (event) => {
        event.preventDefault();
        try {
          const report = await createReport.mutateAsync({
            dataset_id: dataset.id,
            title: title.trim() || undefined,
            analysis_ids: [...selected],
          });
          onDone();
          navigate(`/projects/${dataset.project_id}/reports/${report.id}`);
        } catch (error) {
          toast.error("Couldn’t compile the report", {
            description: error instanceof ApiError ? error.message : undefined,
          });
        }
      }}
    >
      <Label htmlFor="report-title">Title</Label>
      <Input id="report-title" value={title} onChange={(event) => setTitle(event.target.value)} />

      <div className="mt-5 mb-2 flex items-center justify-between">
        <span className="text-[13px] font-medium text-fg">Findings to include</span>
        {completed.length ? (
          <button
            type="button"
            className="cursor-pointer text-xs text-fg-subtle hover:text-fg"
            onClick={() =>
              setSelected(
                selected.size === completed.length ? new Set() : new Set(completed.map((a) => a.id)),
              )
            }
          >
            {selected.size === completed.length ? "Clear all" : "Select all"}
          </button>
        ) : null}
      </div>
      {completed.length ? (
        <ul className="max-h-64 divide-y divide-border overflow-y-auto rounded-lg border border-border">
          {completed.map((analysis) => (
            <li key={analysis.id}>
              <label className="flex cursor-pointer items-start gap-3 px-3 py-2.5 transition-colors hover:bg-surface-2/60">
                <Checkbox
                  className="mt-0.5"
                  checked={selected.has(analysis.id)}
                  onCheckedChange={() => toggle(analysis.id)}
                />
                <span className="min-w-0">
                  <span className="block text-[13px] text-fg">{analysis.question}</span>
                  {analysis.insight ? (
                    <span className="mt-0.5 line-clamp-1 block text-xs text-fg-subtle">
                      {analysis.insight}
                    </span>
                  ) : null}
                </span>
              </label>
            </li>
          ))}
        </ul>
      ) : (
        <p className="rounded-lg border border-dashed border-border-strong px-3 py-4 text-center text-xs text-fg-subtle">
          No answered questions yet — the report will cover the dataset profile and data quality only.
        </p>
      )}

      <DialogFooter>
        <Button variant="ghost" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" loading={createReport.isPending}>
          Compile report
        </Button>
      </DialogFooter>
    </form>
  );
}
