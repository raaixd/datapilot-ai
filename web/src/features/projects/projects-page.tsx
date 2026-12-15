import { ArrowRight, Database, FolderPlus, Info, Plus, Sparkles } from "lucide-react";
import { Link } from "react-router";

import { useAppActions } from "@/app/app-actions";
import { Page, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { QueryErrorState } from "@/features/system/error-pages";
import { useHealth, useProjects } from "@/lib/api/hooks";
import type { Project } from "@/lib/api/types";
import { formatRelative, pluralize } from "@/lib/format";

import { useSampleWorkspace } from "./use-sample-workspace";

const steps = [
  {
    title: "Upload a spreadsheet",
    body: "CSV or Excel. Every column is typed, profiled and checked for quality problems on arrival.",
  },
  {
    title: "Ask in plain English",
    body: "Your question becomes a structured plan, then SQL — validated as a single read-only SELECT before it runs.",
  },
  {
    title: "Inspect the answer",
    body: "Every number traces back to the exact query, the rows it returned and each step in between.",
  },
];

function Onboarding() {
  const { openNewProject } = useAppActions();
  const sample = useSampleWorkspace();
  const { data: health } = useHealth();
  return (
    <Page className="max-w-4xl pt-16 lg:pt-24">
      <div className="animate-rise">
        <p className="mb-4 text-xs font-medium text-fg-subtle">Welcome to Veridex</p>
        <h1 className="max-w-2xl text-[34px] leading-[1.1] font-semibold tracking-[-0.035em] text-balance text-fg sm:text-[40px]">
          Ask your data anything. See exactly how every answer was computed.
        </h1>
        <p className="mt-5 max-w-xl text-[15px] leading-relaxed text-pretty text-fg-muted">
          Veridex turns plain-English questions into validated, read-only SQL — and shows its work. When a
          question is ambiguous, it asks instead of guessing.
        </p>
        <div className="mt-8 flex flex-wrap items-center gap-2.5">
          <Button variant="primary" size="lg" onClick={sample.start} loading={sample.pending}>
            {sample.pending ? null : <Sparkles />}
            Explore with sample data
          </Button>
          <Button size="lg" onClick={openNewProject}>
            <FolderPlus />
            Create a project
          </Button>
        </div>
        {health?.ephemeral_storage ? (
          <p className="mt-5 flex items-center gap-1.5 text-xs text-fg-subtle">
            <Info className="size-3.5 shrink-0" />
            Public demo — projects live in temporary storage and may reset at any time.
          </p>
        ) : null}
      </div>

      <ol className="mt-20 grid animate-rise gap-px overflow-hidden rounded-xl border border-border bg-border [animation-delay:80ms] [animation-fill-mode:backwards] sm:grid-cols-3">
        {steps.map((step, index) => (
          <li key={step.title} className="bg-surface p-5">
            <span className="tabular font-mono text-xs text-fg-faint">0{index + 1}</span>
            <h2 className="mt-3 text-[13.5px] font-semibold text-fg">{step.title}</h2>
            <p className="mt-1.5 text-[13px] leading-relaxed text-pretty text-fg-muted">{step.body}</p>
          </li>
        ))}
      </ol>
    </Page>
  );
}

function ProjectCard({ project }: { project: Project }) {
  return (
    <Link
      to={`/projects/${project.id}`}
      className="group flex flex-col rounded-xl border border-border bg-surface p-5 shadow-sm transition-[border-color,box-shadow] hover:border-border-strong hover:shadow-md"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="grid size-8 place-items-center rounded-lg border border-border bg-surface-2 text-fg-muted">
          <Database className="size-4" />
        </div>
        <ArrowRight className="size-4 -translate-x-1 text-fg-faint opacity-0 transition-all group-hover:translate-x-0 group-hover:opacity-100" />
      </div>
      <h2 className="mt-4 truncate text-sm font-semibold text-fg">{project.name}</h2>
      <p className="mt-1 line-clamp-2 min-h-[2.6em] text-[13px] leading-snug text-fg-muted">
        {project.description || <span className="text-fg-subtle">No description</span>}
      </p>
      <div className="mt-5 flex items-center gap-3 border-t border-border pt-3.5 text-xs text-fg-subtle">
        <span>{pluralize(project.dataset_count, "dataset")}</span>
        <span className="text-fg-faint">·</span>
        <span>{pluralize(project.analysis_count, "question")}</span>
        <span className="ml-auto">{formatRelative(project.updated_at)}</span>
      </div>
    </Link>
  );
}

export function ProjectsPage() {
  const { data: projects, isLoading, error } = useProjects();
  const { openNewProject } = useAppActions();
  const sample = useSampleWorkspace();

  if (error) return <QueryErrorState error={error} />;
  if (!isLoading && projects?.length === 0) return <Onboarding />;

  const hasSample = projects?.some((p) => p.name === "Sample workspace");

  return (
    <Page>
      <PageHeader
        title="Projects"
        description="Each project holds the datasets you question, and the reports you build from the answers."
        actions={
          <>
            {!hasSample && !isLoading ? (
              <Button variant="ghost" onClick={sample.start} loading={sample.pending}>
                Try sample data
              </Button>
            ) : null}
            <Button variant="primary" onClick={openNewProject}>
              <Plus />
              New project
            </Button>
          </>
        }
      />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {isLoading
          ? Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-[178px] rounded-xl" />)
          : projects?.map((project) => <ProjectCard key={project.id} project={project} />)}
      </div>
    </Page>
  );
}
