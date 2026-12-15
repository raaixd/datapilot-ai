/**
 * Wire types for the Veridex REST API (`/api/v1`).
 *
 * These mirror the Pydantic response models in `app/api/schemas/`. When a
 * response model changes on the server, change it here in the same commit.
 */

export type ISODate = string;

/* ------------------------------------------------------------------ system */

export interface Health {
  status: "ok" | "degraded";
  version: string;
  llm_provider: string;
  /** null when running the deterministic offline engine (`mock`). */
  llm_model: string | null;
  database_backend: string;
  storage_backend: "local" | "s3";
  local_mode: boolean;
  /** True on serverless hosts (e.g. the public demo) where state lives in /tmp and may reset. */
  ephemeral_storage: boolean;
  max_upload_mb: number;
  timestamp: ISODate;
}

export interface LatencySummary {
  p50: number;
  p90: number;
  p99: number;
  avg: number;
  min: number;
  max: number;
}

export interface MetricsSnapshot {
  uptime_seconds: number;
  total_requests: number;
  total_errors: number;
  error_rate: number;
  active_analyses: number;
  sql_repair_count: number;
  llm_fallback_count: number;
  latency_ms: LatencySummary;
  status_codes: Record<string, number>;
  requests_by_endpoint: Record<string, number>;
}

/* ---------------------------------------------------------------- projects */

export interface Project {
  id: string;
  name: string;
  description: string | null;
  created_at: ISODate;
  updated_at: ISODate;
  dataset_count: number;
  analysis_count: number;
  report_count: number;
}

export interface ProjectList {
  projects: Project[];
  total: number;
}

/* ---------------------------------------------------------------- datasets */

export type DatasetStatus = "UPLOADED" | "VALIDATING" | "PROCESSING" | "READY" | "FAILED";

export interface Dataset {
  id: string;
  project_id: string;
  filename: string;
  file_type: string;
  file_size: number;
  row_count: number | null;
  column_count: number | null;
  processing_status: DatasetStatus;
  processing_error: string | null;
  analysis_count: number;
  created_at: ISODate;
  updated_at: ISODate;
}

export interface DatasetList {
  datasets: Dataset[];
  total: number;
}

export interface Sample {
  id: string;
  name: string;
  filename: string;
  description: string;
  row_count: number;
  column_count: number;
}

export interface SampleList {
  samples: Sample[];
}

export type InferredType = "numeric" | "categorical" | "datetime" | "boolean" | "text";

export interface ColumnProfile {
  name: string;
  dtype: string;
  inferred_type: InferredType;
  non_null_count: number;
  null_count: number;
  null_pct: number;
  distinct_count: number;
  sample_values: unknown[];
  min: number | null;
  max: number | null;
  mean: number | null;
  std: number | null;
  median: number | null;
  q25: number | null;
  q50: number | null;
  q75: number | null;
  zero_count: number;
  zero_pct: number;
  negative_count: number;
  negative_pct: number;
  outlier_count: number;
  top_values: string[];
  top_frequencies: Record<string, number>;
  cardinality_ratio: number;
  min_date: string | null;
  max_date: string | null;
  date_range_days: number | null;
  avg_text_length: number | null;
  empty_text_pct: number | null;
  distinct_pct: number;
}

export type Severity = "info" | "warning" | "critical";

export interface QualityWarning {
  column: string;
  issue: string;
  severity: Severity;
  message: string;
  affected_rows: number;
}

export interface DataProfile {
  row_count: number;
  column_count: number;
  duplicate_row_count: number;
  null_row_count: number;
  memory_bytes: number;
  memory_mb: number;
  profiled_at: ISODate;
  columns: ColumnProfile[];
  warnings: QualityWarning[];
}

export type SemanticType =
  | "currency"
  | "percentage"
  | "identifier"
  | "categorical"
  | "datetime"
  | "numeric"
  | "text"
  | "boolean"
  | "unknown";

export interface SemanticColumn {
  name: string;
  physical_type: string;
  semantic_type: SemanticType;
  nullable: boolean;
  description: string;
  is_identifier: boolean;
  is_potential_target: boolean;
  is_suspicious: boolean;
  suspicious_reason: string | null;
  statistics: Record<string, unknown>;
}

export interface SemanticSchema {
  dataset_id: string;
  row_count: number;
  column_count: number;
  primary_key_candidate: string | null;
  target_variable_candidates: string[];
  suspicious_columns: string[];
  columns: SemanticColumn[];
}

export interface DatasetProfile {
  id: string;
  profile: DataProfile;
  semantic_schema: SemanticSchema;
}

export interface DatasetRows {
  columns: { name: string; type: string }[];
  rows: Record<string, unknown>[];
  total: number;
  offset: number;
  limit: number;
}

export interface Suggestions {
  questions: string[];
}

/* ---------------------------------------------------------------- analyses */

export type Scope = "in_scope" | "ambiguous" | "out_of_scope" | "unsafe";

export type AnalysisStatus = "completed" | "needs_clarification" | "out_of_scope" | "refused" | "failed";

export interface AnalysisFilter {
  column: string;
  op: string;
  value: string;
}

export interface AnalysisPlan {
  intent: string;
  table: string | null;
  metric_column: string | null;
  aggregation: string | null;
  dimension_column: string | null;
  date_column: string | null;
  filters: AnalysisFilter[];
  chart_type: string;
  sort_direction: "asc" | "desc" | null;
  limit: number | null;
  time_granularity: string;
  metric_alias: string | null;
  ambiguous_options: string[];
  clarification_needed: string | null;
  question: string;
}

export interface ChartSpec {
  type: "bar" | "line";
  /** Column plotted on the category / time axis. */
  x: string;
  /** Numeric column plotted as the value. */
  y: string;
  /** Optional column that splits the data into multiple series. */
  series: string | null;
}

/** A way to resolve an ambiguous question, with the exact follow-up to ask. */
export interface Clarification {
  label: string;
  column: string;
  question: string;
}

export interface CorrectionAttempt {
  attempt: number;
  sql: string;
  error: string;
  error_type: string | null;
}

export interface Analysis {
  id: string;
  dataset_id: string;
  question: string;
  status: AnalysisStatus;
  scope: Scope;
  success: boolean;
  /** Grounded narrative, present when status is "completed". */
  insight: string | null;
  /** User-facing explanation for every non-completed status. */
  message: string | null;
  sql: string | null;
  plan: AnalysisPlan | null;
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
  metrics: Record<string, unknown>;
  chart: ChartSpec | null;
  follow_up_questions: string[];
  /** Raw option labels from the engine; prefer `clarifications`. */
  clarification_options: string[];
  clarifications: Clarification[];
  notes: string[];
  data_quality_warnings: QualityWarning[];
  llm_provider: string | null;
  retry_count: number;
  correction_history: CorrectionAttempt[];
  timings: { llm_ms: number; sql_ms: number; total_ms: number };
  created_at: ISODate;
}

export interface AnalysisList {
  /** Newest first. */
  analyses: Analysis[];
  total: number;
}

/* ----------------------------------------------------------------- reports */

export interface ReportSummary {
  id: string;
  title: string;
  project_id: string;
  dataset_id: string;
  dataset_name: string | null;
  summary: string | null;
  analysis_count: number;
  created_at: ISODate;
}

export interface Report extends ReportSummary {
  markdown: string;
  content: Record<string, unknown>;
}

export interface ReportList {
  reports: ReportSummary[];
  total: number;
}

export type ReportFormat = "md" | "pdf" | "json";

/* ------------------------------------------------------------------ errors */

export interface ApiErrorBody {
  detail: string | { msg: string }[];
}
