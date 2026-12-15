import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type {
  Analysis,
  AnalysisList,
  Dataset,
  DatasetList,
  DatasetProfile,
  DatasetRows,
  Health,
  MetricsSnapshot,
  Project,
  ProjectList,
  Report,
  ReportList,
  SampleList,
  Suggestions,
} from "./types";

export const keys = {
  health: ["health"] as const,
  metrics: ["metrics"] as const,
  samples: ["samples"] as const,
  projects: ["projects"] as const,
  project: (id: string) => ["projects", id] as const,
  datasets: (projectId: string) => ["projects", projectId, "datasets"] as const,
  dataset: (id: string) => ["datasets", id] as const,
  profile: (id: string) => ["datasets", id, "profile"] as const,
  rows: (id: string, offset: number, limit: number) => ["datasets", id, "rows", offset, limit] as const,
  suggestions: (id: string) => ["datasets", id, "suggestions"] as const,
  analyses: (datasetId: string) => ["datasets", datasetId, "analyses"] as const,
  reports: (projectId: string) => ["projects", projectId, "reports"] as const,
  report: (id: string) => ["reports", id] as const,
};

/* ------------------------------------------------------------------ system */

export const useHealth = () =>
  useQuery({
    queryKey: keys.health,
    queryFn: ({ signal }) => api.get<Health>("/health", undefined, signal),
    staleTime: 60_000,
    retry: 1,
  });

export const useMetrics = () =>
  useQuery({
    queryKey: keys.metrics,
    queryFn: ({ signal }) => api.get<{ metrics: MetricsSnapshot }>("/metrics", undefined, signal),
    select: (data) => data.metrics,
    refetchInterval: 5_000,
  });

export const useSamples = () =>
  useQuery({
    queryKey: keys.samples,
    queryFn: ({ signal }) => api.get<SampleList>("/samples", undefined, signal),
    select: (data) => data.samples,
    staleTime: Infinity,
  });

/* ---------------------------------------------------------------- projects */

export const useProjects = () =>
  useQuery({
    queryKey: keys.projects,
    queryFn: ({ signal }) => api.get<ProjectList>("/projects", undefined, signal),
    select: (data) => data.projects,
  });

export const useProject = (id: string | undefined) =>
  useQuery({
    queryKey: keys.project(id ?? ""),
    queryFn: ({ signal }) => api.get<Project>(`/projects/${id}`, undefined, signal),
    enabled: Boolean(id),
  });

export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { name: string; description?: string | null }) =>
      api.post<Project>("/projects", input),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.projects }),
  });
}

export function useUpdateProject(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { name?: string; description?: string | null }) =>
      api.patch<Project>(`/projects/${id}`, input),
    onSuccess: (project) => {
      qc.setQueryData(keys.project(id), project);
      qc.invalidateQueries({ queryKey: keys.projects, exact: true });
    },
  });
}

export function useDeleteProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/projects/${id}`),
    onSuccess: (_data, id) => {
      forgetDeleted(qc, keys.project(id));
      qc.invalidateQueries({ queryKey: keys.projects, exact: true });
    },
  });
}

/* ---------------------------------------------------------------- datasets */

export const useDatasets = (projectId: string | undefined) =>
  useQuery({
    queryKey: keys.datasets(projectId ?? ""),
    queryFn: ({ signal }) => api.get<DatasetList>(`/projects/${projectId}/datasets`, undefined, signal),
    select: (data) => data.datasets,
    enabled: Boolean(projectId),
  });

export const useDataset = (id: string | undefined) =>
  useQuery({
    queryKey: keys.dataset(id ?? ""),
    queryFn: ({ signal }) => api.get<Dataset>(`/datasets/${id}`, undefined, signal),
    enabled: Boolean(id),
  });

export const useDatasetProfile = (id: string | undefined) =>
  useQuery({
    queryKey: keys.profile(id ?? ""),
    queryFn: ({ signal }) => api.get<DatasetProfile>(`/datasets/${id}/profile`, undefined, signal),
    enabled: Boolean(id),
    staleTime: Infinity,
  });

export const useDatasetRows = (id: string | undefined, offset: number, limit: number) =>
  useQuery({
    queryKey: keys.rows(id ?? "", offset, limit),
    queryFn: ({ signal }) => api.get<DatasetRows>(`/datasets/${id}/rows`, { offset, limit }, signal),
    enabled: Boolean(id),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  });

export const useSuggestions = (id: string | undefined) =>
  useQuery({
    queryKey: keys.suggestions(id ?? ""),
    queryFn: ({ signal }) => api.get<Suggestions>(`/datasets/${id}/suggestions`, undefined, signal),
    select: (data) => data.questions,
    enabled: Boolean(id),
    staleTime: Infinity,
  });

/**
 * Drop cached data for something that was just deleted -- but only once the
 * page showing it has unmounted. Removing an active query makes its observers
 * refetch immediately, which 404s against the deleted resource.
 */
function forgetDeleted(qc: ReturnType<typeof useQueryClient>, queryKey: readonly unknown[]) {
  void qc.cancelQueries({ queryKey });
  window.setTimeout(() => qc.removeQueries({ queryKey, type: "inactive" }), 1000);
}

function invalidateProjectTree(qc: ReturnType<typeof useQueryClient>, projectId: string) {
  qc.invalidateQueries({ queryKey: keys.datasets(projectId) });
  qc.invalidateQueries({ queryKey: keys.project(projectId), exact: true });
  qc.invalidateQueries({ queryKey: keys.projects, exact: true });
}

export function useUploadDataset(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api.post<Dataset>(`/projects/${projectId}/datasets`, form);
    },
    onSuccess: () => invalidateProjectTree(qc, projectId),
  });
}

export function useAddSample(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (sampleId: string) => api.post<Dataset>(`/projects/${projectId}/samples/${sampleId}`),
    onSuccess: () => invalidateProjectTree(qc, projectId),
  });
}

export function useDeleteDataset(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (datasetId: string) => api.delete(`/datasets/${datasetId}`),
    onSuccess: (_data, datasetId) => {
      forgetDeleted(qc, keys.dataset(datasetId));
      invalidateProjectTree(qc, projectId);
      qc.invalidateQueries({ queryKey: keys.reports(projectId) });
    },
  });
}

/* ---------------------------------------------------------------- analyses */

export const useAnalyses = (datasetId: string | undefined) =>
  useQuery({
    queryKey: keys.analyses(datasetId ?? ""),
    queryFn: ({ signal }) => api.get<AnalysisList>(`/datasets/${datasetId}/analyses`, { limit: 200 }, signal),
    select: (data) => data.analyses,
    enabled: Boolean(datasetId),
  });

export function useAnalyze(datasetId: string, projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (question: string) => api.post<Analysis>(`/datasets/${datasetId}/analyze`, { question }),
    onSuccess: (analysis) => {
      qc.setQueryData<AnalysisList>(keys.analyses(datasetId), (prev) =>
        prev
          ? {
              analyses: [analysis, ...prev.analyses.filter((a) => a.id !== analysis.id)],
              total: prev.total + 1,
            }
          : prev,
      );
      qc.invalidateQueries({ queryKey: keys.dataset(datasetId), exact: true });
      invalidateProjectTree(qc, projectId);
    },
  });
}

export function useDeleteAnalysis(datasetId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (analysisId: string) => api.delete(`/analyses/${analysisId}`),
    onMutate: async (analysisId) => {
      await qc.cancelQueries({ queryKey: keys.analyses(datasetId) });
      qc.setQueryData<AnalysisList>(keys.analyses(datasetId), (prev) =>
        prev
          ? { analyses: prev.analyses.filter((a) => a.id !== analysisId), total: Math.max(0, prev.total - 1) }
          : prev,
      );
    },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.analyses(datasetId) }),
  });
}

/* ----------------------------------------------------------------- reports */

export const useReports = (projectId: string | undefined) =>
  useQuery({
    queryKey: keys.reports(projectId ?? ""),
    queryFn: ({ signal }) => api.get<ReportList>("/reports", { project_id: projectId }, signal),
    select: (data) => data.reports,
    enabled: Boolean(projectId),
  });

export const useReport = (id: string | undefined) =>
  useQuery({
    queryKey: keys.report(id ?? ""),
    queryFn: ({ signal }) => api.get<Report>(`/reports/${id}`, undefined, signal),
    enabled: Boolean(id),
    staleTime: Infinity,
  });

export function useCreateReport(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { dataset_id: string; title?: string; analysis_ids?: string[] }) =>
      api.post<Report>("/reports", input),
    onSuccess: (report) => {
      qc.setQueryData(keys.report(report.id), report);
      qc.invalidateQueries({ queryKey: keys.reports(projectId) });
      qc.invalidateQueries({ queryKey: keys.projects, exact: true });
    },
  });
}

export function useDeleteReport(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (reportId: string) => api.delete(`/reports/${reportId}`),
    onSuccess: (_data, reportId) => {
      forgetDeleted(qc, keys.report(reportId));
      qc.invalidateQueries({ queryKey: keys.reports(projectId) });
      qc.invalidateQueries({ queryKey: keys.projects, exact: true });
    },
  });
}
