# Architecture

Veridex is a single FastAPI service plus a React single-page app. In production
the API also serves the built SPA, so one process (or one container, or one
Vercel deployment) is the whole product.

```
 Browser ── React SPA (web/) ──────────────┐
                                           │  /api/v1  (JSON over HTTP)
                                           ▼
                                  FastAPI  (app/api)
                                           │
            ┌──────────────────────────────┼───────────────────────────┐
            ▼                              ▼                           ▼
   Metadata DB (SQLAlchemy)       Object storage               Analysis engine
   SQLite or PostgreSQL           local disk or S3             (app/agents, app/llm)
   projects, datasets,            raw uploads,                 runs against an
   analyses, reports              profiles, schemas            a private copy of
                                                                the dataset
```

## Request lifecycle of a question

Every question goes through the same pipeline in
[`app/agents/orchestrator.py`](../app/agents/orchestrator.py). Each stage is
recorded and returned to the client, which renders it as *How this answer was
computed*.

| # | Stage | Module | Uses the model? |
|---|---|---|---|
| 1 | **Scope check** — refuses destructive or prompt-injection requests and questions unrelated to the data | `agents/scope_classifier.py` | No |
| 2 | **Plan** — the question becomes a structured JSON plan (intent, metric, aggregation, dimension, filters, limit) that is validated against the schema | `agents/planner.py` | Yes |
| 3 | **Clarify** — ambiguous plans (two plausible metrics, a filter value that doesn't exist, a grouping the data lacks) stop here and ask | `agents/planner.py`, `services/analysis.py` | — |
| 4 | **SQL generation** — SQL is written from the plan, with retrieved business-term guidance | `agents/sql_generator.py`, `rag/` | Yes |
| 5 | **Validation** — only a single read-only `SELECT`/`WITH` over known tables passes; a row limit is enforced | `agents/sql_validator.py` | No |
| 6 | **Execution** — runs on a private, per-dataset SQLite (or DuckDB) copy of the data; failures are classified and repaired up to `MAX_SQL_REPAIR_ATTEMPTS` times, each repair re-validated | `data/database.py` | Repairs only |
| 7 | **Metrics** — totals, extremes, shares, period-over-period change, outliers — computed in Python from the full result | `analytics/metrics.py` | No |
| 8 | **Chart** — a chart is chosen only when the result shape supports it | `visualization/grounded_charts.py` | No |
| 9 | **Narration** — the insight is written from the computed metrics and a preview of the first 10 result rows, never from the raw dataset | `agents/orchestrator.py`, `llm/prompts.py` | Yes |

Three intents — missing values, duplicates and descriptive statistics — are
answered straight from the dataset profile and skip SQL entirely.

The orchestrator never fabricates: if planning fails, validation rejects the
SQL, or execution keeps failing, the analysis is stored as `failed` with the
reason, not as an answer.

## Language models

`app/llm/factory.py` builds the configured client. The default, `mock`, is a
deterministic rule-based engine that implements the same interface; the test
suite and the evaluation benchmark run against it, so neither needs a network
connection or an API key. A primary/fallback pair can be configured so a
rate-limited provider degrades gracefully. See
[llm-providers.md](llm-providers.md).

## Data ingestion

Uploads (`.csv`, `.xlsx`, or `.xls` with the optional `xlrd` package; up to
`MAX_UPLOAD_MB`, default 50, or 4 on Vercel) are written to object storage under a
deterministic key layout:

```
raw/{project_id}/{dataset_id}/{filename}
metadata/{project_id}/{dataset_id}/profile.json
metadata/{project_id}/{dataset_id}/semantic_schema.json
```

The dataset is then loaded with encoding fallback (UTF-8, then cp1252),
profiled (types, completeness, distinct counts, distributions, outliers,
duplicates, quality warnings) and given a semantic schema (identifier,
categorical, currency, datetime, …). The API runs this inline on upload in
every mode; on AWS the S3-triggered Lambda in
[`lambdas/dataset_processor`](../lambdas/dataset_processor/handler.py) runs
the same code for each `raw/` upload as well (re-processing is safe).

## Persistence

The metadata database holds projects, datasets, analyses (question, plan, SQL,
result preview, metrics, pipeline details) and reports. Tables are created on
startup (along with any missing additive columns); [Alembic](../alembic)
migrations cover upgrades of existing databases. SQLite is the default; any SQLAlchemy URL works, and PostgreSQL is
what the AWS deployment uses.

## The API

Everything lives under `/api/v1`; interactive documentation is served at
`/docs`. Error responses share one shape: `{"detail": ...}` — a message
string, or FastAPI's list of field errors for request validation — with a
meaningful status code (`400` unsupported or unreadable file, `404` missing,
`409` dataset not ready or duplicate project name, `413` upload too large,
`422` invalid input).

| Resource | Endpoints |
|---|---|
| Projects | `GET/POST /projects`, `GET/PATCH/DELETE /projects/{id}` |
| Datasets | `GET/POST /projects/{id}/datasets`, `GET/DELETE /datasets/{id}`, `GET /datasets/{id}/profile`, `/rows`, `/suggestions` |
| Samples | `GET /samples`, `POST /projects/{id}/samples/{sample_id}` |
| Analyses | `POST /datasets/{id}/analyze`, `GET /datasets/{id}/analyses`, `GET/DELETE /analyses/{id}` |
| Reports | `GET/POST /reports`, `GET/DELETE /reports/{id}`, `GET /reports/{id}/export?format=md\|pdf\|json` |
| System | `GET /health` (also served at the root `/health`), `GET /ready`, `GET /metrics` |

## The web app

`web/` is a Vite + React 19 + TypeScript app styled with Tailwind CSS v4.
Server state goes through TanStack Query (`src/lib/api/hooks.ts`), routes are
lazy-loaded, and every screen has loading, empty and error states. Its design
rules — tokens, type, charts — are documented in [design.md](design.md).

```
web/src/
  app/          shell, sidebar, command palette, router
  components/   design-system primitives (ui/) and shared pieces
  features/     projects, datasets, analysis, reports, system
  lib/          API client and hooks, formatting, theme, SQL formatter
  styles/       design tokens
```

## Safety model

- The model never touches the database. Its SQL is validated in code — single
  statement, read-only, known tables only, no system catalogs, enforced
  `LIMIT` — before execution, and so is every repair attempt.
- Each dataset is queried through its own temporary SQLite (or DuckDB) copy
  (cached while in use, deleted on eviction), so even a validator bypass could
  not reach another dataset or alter the stored original. On SQLite, a
  read-only authorizer in `data/database.py` also denies writes, schema
  changes, `sqlite_*` tables and file/extension functions while generated SQL
  runs, and at most `MAX_RESULT_ROWS` rows are fetched.
- Destructive and prompt-injection requests are refused before planning.
- `tests/test_sql_validator.py` and the evaluation benchmark include a
  simulated malicious model that returns `DROP`/`DELETE` statements, and
  assert nothing destructive ever executes.
