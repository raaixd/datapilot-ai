import { FileSpreadsheet, Upload } from "lucide-react";
import { useCallback, useRef, useState } from "react";

import { cn } from "@/lib/cn";
import { ACCEPTED_EXTENSIONS } from "@/lib/files";

import { Spinner } from "./ui/spinner";

export function FileDropzone({
  onFile,
  busy,
  busyLabel = "Uploading and profiling…",
  compact,
  className,
}: {
  onFile: (file: File) => void;
  busy?: boolean;
  busyLabel?: string;
  compact?: boolean;
  className?: string;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const handleFiles = useCallback(
    (files: FileList | null) => {
      const file = files?.[0];
      if (file && !busy) onFile(file);
    },
    [busy, onFile],
  );

  return (
    <div
      role="button"
      tabIndex={0}
      aria-label="Upload a dataset"
      aria-busy={busy}
      onClick={() => !busy && inputRef.current?.click()}
      onKeyDown={(event) => {
        if ((event.key === "Enter" || event.key === " ") && !busy) {
          event.preventDefault();
          inputRef.current?.click();
        }
      }}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        handleFiles(event.dataTransfer.files);
      }}
      className={cn(
        "group relative flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-border-strong bg-surface text-center transition-[border-color,background-color]",
        compact ? "gap-2 px-4 py-6" : "gap-3 px-6 py-10",
        dragging ? "border-ring bg-info-bg" : "hover:border-fg-faint hover:bg-surface-2/50",
        busy && "cursor-progress",
        className,
      )}
    >
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED_EXTENSIONS.join(",")}
        className="sr-only"
        tabIndex={-1}
        onChange={(event) => {
          handleFiles(event.target.files);
          event.target.value = "";
        }}
      />
      <div
        className={cn(
          "grid place-items-center rounded-xl border border-border bg-surface shadow-sm transition-transform group-hover:-translate-y-0.5",
          compact ? "size-9" : "size-11",
        )}
      >
        {busy ? (
          <Spinner className="text-fg-muted" />
        ) : dragging ? (
          <FileSpreadsheet className="size-[18px] text-info" />
        ) : (
          <Upload className="size-[18px] text-fg-muted" />
        )}
      </div>
      <div>
        <p className="text-[13px] font-medium text-fg">
          {busy ? busyLabel : dragging ? "Drop to upload" : "Drop a file here, or click to browse"}
        </p>
        <p className="mt-0.5 text-xs text-fg-subtle">CSV or Excel · profiled automatically on upload</p>
      </div>
    </div>
  );
}
