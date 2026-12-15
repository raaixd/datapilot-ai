import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router";

import { DataTable } from "@/components/data-table";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { QueryErrorState } from "@/features/system/error-pages";
import { useDatasetRows } from "@/lib/api/hooks";
import { formatNumber } from "@/lib/format";

const PAGE_SIZE = 100;

export default function DataView() {
  const { datasetId = "" } = useParams();
  const [offset, setOffset] = useState(0);
  const { data, isLoading, isFetching, error } = useDatasetRows(datasetId, offset, PAGE_SIZE);

  if (error) return <QueryErrorState error={error} entity="dataset" />;

  const total = data?.total ?? 0;
  const end = Math.min(offset + PAGE_SIZE, total);

  return (
    <div className="mx-auto max-w-6xl px-6 py-8 lg:px-10">
      <div className="mb-3 flex items-center justify-between gap-3">
        <p className="tabular flex items-center gap-2 text-xs text-fg-subtle">
          {data ? (
            <>
              Rows {formatNumber(offset + 1)}–{formatNumber(end)} of {formatNumber(total)}
            </>
          ) : (
            "Loading rows…"
          )}
          {isFetching && data ? <Spinner className="size-3" /> : null}
        </p>
        <div className="flex items-center gap-1">
          <Button
            size="icon-sm"
            aria-label="Previous page"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
          >
            <ChevronLeft />
          </Button>
          <Button
            size="icon-sm"
            aria-label="Next page"
            disabled={end >= total}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            <ChevronRight />
          </Button>
        </div>
      </div>
      {isLoading || !data ? (
        <Skeleton className="h-[480px] rounded-lg" />
      ) : (
        <DataTable
          columns={data.columns.map((c) => c.name)}
          rows={data.rows}
          maxHeight="calc(100dvh - 290px)"
          showIndex
          rowOffset={offset}
          // Rows arrive a page at a time; sorting one page would mislead.
          sortable={false}
          className="bg-surface shadow-sm"
        />
      )}
    </div>
  );
}
