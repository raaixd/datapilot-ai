import * as Popover from "@radix-ui/react-popover";
import { ArrowUp, ArrowUpRight, Columns3 } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useParams } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api/client";
import {
  useAnalyses,
  useAnalyze,
  useDataset,
  useDatasetProfile,
  useDeleteAnalysis,
  useSuggestions,
} from "@/lib/api/hooks";
import type { SemanticColumn } from "@/lib/api/types";
import { cn } from "@/lib/cn";
import { SemanticIcon } from "@/features/datasets/semantic-icon";
import { datasetName } from "@/lib/format";

import { AnalysisCard, PendingCard } from "./analysis-card";

const MAX_LENGTH = 1000;

function ColumnPicker({ columns, onPick }: { columns: SemanticColumn[]; onPick: (name: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Tooltip content="Insert a column name">
        <Popover.Trigger asChild>
          <Button variant="ghost" size="sm" className="text-fg-subtle" aria-label="Columns">
            <Columns3 />
            Columns
          </Button>
        </Popover.Trigger>
      </Tooltip>
      <Popover.Portal>
        <Popover.Content
          side="top"
          align="start"
          sideOffset={8}
          className="z-50 max-h-72 w-64 overflow-y-auto rounded-lg border border-border bg-surface p-1 shadow-lg data-[state=open]:animate-pop"
        >
          {columns.map((column) => (
            <button
              key={column.name}
              type="button"
              onClick={() => {
                onPick(column.name);
                setOpen(false);
              }}
              className="flex h-8 w-full cursor-pointer items-center gap-2 rounded-md px-2 text-left text-[13px] hover:bg-surface-2 [&_svg]:size-3.5 [&_svg]:text-fg-subtle"
            >
              <SemanticIcon type={column.semantic_type} />
              <span className="flex-1 truncate font-mono text-xs text-fg">{column.name}</span>
              <span className="text-2xs text-fg-subtle">{column.semantic_type}</span>
            </button>
          ))}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

function Composer({
  onSubmit,
  busy,
  placeholder,
  columns,
  inputRef,
}: {
  onSubmit: (question: string) => void;
  busy: boolean;
  placeholder: string;
  columns: SemanticColumn[];
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
}) {
  const [value, setValue] = useState("");

  useLayoutEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [value, inputRef]);

  const submit = () => {
    const question = value.trim();
    if (!question || busy) return;
    onSubmit(question);
    setValue("");
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
      className="rounded-xl border border-border-strong bg-surface shadow-md transition-[border-color,box-shadow] focus-within:border-fg-faint focus-within:ring-4 focus-within:ring-fg/[0.045]"
    >
      <label htmlFor="ask-input" className="sr-only">
        Ask a question
      </label>
      <textarea
        id="ask-input"
        ref={inputRef}
        rows={1}
        value={value}
        maxLength={MAX_LENGTH}
        placeholder={placeholder}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            submit();
          }
        }}
        className="block w-full resize-none bg-transparent px-4 pt-3.5 pb-1 text-sm leading-relaxed text-fg outline-none placeholder:text-fg-subtle"
      />
      <div className="flex items-center justify-between gap-2 px-2 pb-2">
        <div className="flex items-center gap-1">
          {columns.length ? (
            <ColumnPicker
              columns={columns}
              onPick={(name) => {
                setValue((current) =>
                  current && !current.endsWith(" ") ? `${current} ${name} ` : `${current}${name} `,
                );
                inputRef.current?.focus();
              }}
            />
          ) : null}
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden items-center gap-1 text-2xs text-fg-subtle sm:flex">
            <Kbd>⏎</Kbd> to ask · <Kbd>⇧</Kbd>
            <Kbd>⏎</Kbd> new line
          </span>
          <Button
            type="submit"
            variant="primary"
            size="icon"
            aria-label="Ask"
            disabled={!value.trim() || busy}
            loading={busy}
          >
            {busy ? null : <ArrowUp />}
          </Button>
        </div>
      </div>
    </form>
  );
}

function Suggestions({
  datasetLabel,
  questions,
  loading,
  onAsk,
}: {
  datasetLabel: string;
  questions: string[] | undefined;
  loading: boolean;
  onAsk: (q: string) => void;
}) {
  return (
    <div className="mx-auto max-w-2xl animate-rise pt-10 pb-6 sm:pt-16">
      <h2 className="text-lg font-semibold tracking-[-0.02em] text-fg">What would you like to know?</h2>
      <p className="mt-1.5 text-[13.5px] text-pretty text-fg-muted">
        Ask about <span className="font-medium text-fg">{datasetLabel}</span> in plain English. Each answer
        comes with the SQL that produced it, and Veridex will ask you to clarify rather than guess.
      </p>
      <div className="mt-7 text-xs font-medium text-fg-subtle">Try asking</div>
      <ul className="mt-2 divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
        {loading
          ? Array.from({ length: 4 }, (_, i) => (
              <li key={i} className="px-4 py-3">
                <Skeleton className="h-4 w-2/3" />
              </li>
            ))
          : questions?.map((question) => (
              <li key={question}>
                <button
                  type="button"
                  onClick={() => onAsk(question)}
                  className="group flex w-full cursor-pointer items-center gap-3 px-4 py-3 text-left text-[13.5px] text-fg-muted transition-colors hover:bg-surface-2/60 hover:text-fg"
                >
                  <span className="flex-1">{question}</span>
                  <ArrowUpRight className="size-4 text-fg-faint transition-colors group-hover:text-fg-muted" />
                </button>
              </li>
            ))}
      </ul>
    </div>
  );
}

export default function AskView() {
  const { projectId = "", datasetId = "" } = useParams();
  const dataset = useDataset(datasetId);
  const analyses = useAnalyses(datasetId);
  const suggestions = useSuggestions(datasetId);
  const profile = useDatasetProfile(datasetId);
  const analyze = useAnalyze(datasetId, projectId);
  const deleteAnalysis = useDeleteAnalysis(datasetId);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);

  const thread = useMemo(() => [...(analyses.data ?? [])].reverse(), [analyses.data]);
  const columns = profile.data?.semantic_schema.columns ?? [];
  const label = dataset.data ? datasetName(dataset.data.filename) : "this dataset";

  const scrollToBottom = useCallback((behavior: ScrollBehavior = "smooth") => {
    requestAnimationFrame(() => bottomRef.current?.scrollIntoView({ behavior, block: "end" }));
  }, []);

  // Land at the latest answer when the thread first loads.
  const loaded = analyses.isSuccess;
  useEffect(() => {
    if (loaded) scrollToBottom("instant");
  }, [loaded, scrollToBottom]);

  useEffect(() => {
    if (loaded) inputRef.current?.focus();
  }, [loaded]);

  const ask = useCallback(
    (question: string) => {
      if (analyze.isPending) return;
      setPendingQuestion(question);
      scrollToBottom();
      analyze.mutate(question, {
        onSuccess: () => scrollToBottom(),
        onError: (error) =>
          toast.error("Couldn’t run that question", {
            description: error instanceof ApiError ? error.message : undefined,
          }),
        onSettled: () => setPendingQuestion(null),
      });
    },
    [analyze, scrollToBottom],
  );

  const busy = analyze.isPending;
  const empty = loaded && thread.length === 0 && !pendingQuestion;

  return (
    <div className="flex min-h-full flex-col">
      <div className="mx-auto w-full max-w-3xl flex-1 px-6 lg:px-8">
        {analyses.isLoading ? (
          <div className="space-y-10 pt-10">
            <Skeleton className="h-56 rounded-xl" />
          </div>
        ) : empty ? (
          <Suggestions
            datasetLabel={label}
            questions={suggestions.data}
            loading={suggestions.isLoading}
            onAsk={ask}
          />
        ) : (
          <div className="space-y-12 pt-8 pb-10">
            {thread.map((analysis) => (
              <AnalysisCard
                key={analysis.id}
                analysis={analysis}
                busy={busy}
                onAsk={ask}
                onDelete={() =>
                  deleteAnalysis.mutate(analysis.id, {
                    onError: (error) =>
                      toast.error("Couldn’t remove that question", {
                        description: error instanceof ApiError ? error.message : undefined,
                      }),
                  })
                }
              />
            ))}
            {pendingQuestion ? <PendingCard question={pendingQuestion} /> : null}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="sticky bottom-0 z-10 bg-gradient-to-t from-surface from-60% to-transparent pt-6 pb-5">
        <div className={cn("mx-auto w-full max-w-3xl px-6 lg:px-8")}>
          <Composer
            onSubmit={ask}
            busy={busy}
            columns={columns}
            inputRef={inputRef}
            placeholder={thread.length ? "Ask a follow-up…" : `Ask a question about ${label}…`}
          />
        </div>
      </div>
    </div>
  );
}
