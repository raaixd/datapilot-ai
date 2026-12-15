# Changelog

All notable changes to Veridex. Versions follow [Semantic Versioning](https://semver.org).

## 1.1.0 — 2026-12-15

A hardening release from two rounds of review.

### Added

- `median` and `count_distinct` aggregations ("median revenue", "how many
  unique customers").
- Date filters in the built-in planner: years, quarters and months ("revenue
  in 2024", "Q1 2024", "March 2024"), plus yearly, quarterly, weekly and
  daily trends.
- When a question groups by something the data doesn't have ("sales by
  country", "top 5 cities"), Veridex asks, and offers follow-ups that swap
  in a real column.
- Semicolon-, tab- and pipe-delimited CSVs are detected automatically.
- The upload limit is published in `/api/v1/health` (4 MB on Vercel) and
  checked in the browser before uploading.

### Changed

- The SQL validator ignores keywords inside string literals, quoted column
  names and comments, blocks every `sqlite_*` table and `pragma_*` function,
  checks comma-joined tables, and appends its `LIMIT` on a new line. The
  engine also enforces read-only access with a SQLite authorizer and reads at
  most the row limit.
- Rankings skip rows with no value in the grouping column; NULL groups
  elsewhere read "(missing)", and trends always read in date order.
- Stat tiles, axes and tooltips use consistent number formats; averages are
  never summed into a "Total"; multi-series trends with gaps are drawn as
  points instead of invented curves.
- Upload errors explain what's wrong with the file instead of echoing parser
  internals; binary files renamed to `.csv` are rejected.
- The status page reports the server (5xx) error rate.

### Fixed

- Questions that used to get a silently different answer now get the right
  one or say what they can't do: ignored date filters, "online vs retail
  store" filtering to one value, "what percent comes from North" returning a
  plain total, unique counts returning row counts, "max"/"bottom N" being
  ignored, two groupings at once, standard deviations and percentiles, and
  relative dates such as "last year".
- The LLM planner prompt now lists the intents and aggregations the
  pipeline accepts; plans using "comparison" or omitting the metric for a
  count were being discarded.
- CSVs with a trailing comma on every row no longer shift values one column
  left; semicolon files with decimal commas ("1,5") parse as numbers, not
  15; text dates in mixed formats are normalized so monthly trends include
  them.
- Deleting a dataset while a question is running returns 404 instead of 500;
  NUL characters in questions, project names and report titles are dropped
  (PostgreSQL rejects them); a file whose cells are all empty is rejected on
  upload.
- Anomaly checks on a column with one value or infinite values fail with a
  clear message instead of running a broken query.
- LLM fallbacks are counted in `/api/v1/metrics` (the count was always 0).
- Files with headers differing only by case (`Region`, `region`) no longer
  become unusable; Excel files with datetime columns profile correctly.
- Opening Export on a report no longer crashes the page.
- Compile report preselects findings that load after the dialog opens;
  dialogs reset when reopened; an unsent question no longer follows you to
  another dataset; failed deletes show an error instead of failing silently.
- Long project names and questions wrap instead of overflowing; numeric
  table columns align on the decimal point; the Data tab no longer sorts
  one page as if it were the whole dataset.
- Keyboard and contrast fixes: one tab stop per chart and segmented
  control, the platform's own shortcut label (⌘K or Ctrl K), and
  secondary text at WCAG AA contrast.

## 1.0.0 — 2026-12-15

The first stable release: a new web app, a consolidated API, and deployment
targets for Docker, Vercel and AWS.

### Added

- **Web app** (`web/`) — React 19, TypeScript and Tailwind CSS, replacing the
  Streamlit prototype. Projects and datasets, a conversational Ask view with
  insight-first answers, headline figures, charts, tables and formatted SQL,
  a step-by-step *How this answer was computed* trace, dataset profiles,
  paginated data browsing, compiled reports with Markdown/PDF/JSON export, a
  system status page, a command palette, light and dark themes, and a
  responsive layout.
- **One-click sample data** — two bundled datasets with different schemas,
  available from the home page and via `GET /api/v1/samples`.
- **Actionable clarifications** — ambiguous questions return ready-to-ask
  alternatives (`clarifications` on the analysis response).
- **Missing-dimension detection** — asking to group by something the data
  doesn't have ("top regions" on a dataset without a region column) asks for
  clarification instead of answering a different question.
- Richer metrics for narration: lowest entry, first/last period and overall
  change for trends.
- Suggested questions and follow-ups derived from each dataset's schema.
- Docker image (multi-stage, non-root, health-checked) and Compose file.
- Vercel deployment (`vercel.json`, `api/index.py`); the app labels itself a
  public demo when its storage is ephemeral.
- `Makefile`, `scripts/dev.sh`, and a CI workflow covering lint, tests, the
  evaluation benchmark, the web build and Terraform validation.
- Documentation: architecture, deployment, design system and LLM providers.

### Changed

- Every endpoint now lives under `/api/v1`, with consistent error responses;
  the API serves the built web app from `/`.
- The metadata database is created on startup; a new Alembic migration
  stores per-analysis pipeline details.
- Insight narration is written as plain, specific sentences
  ("Apparel leads with 114,465.14 in total revenue, 23.6% of …").
- Default Anthropic model is `claude-sonnet-5-5`.
- Python dependencies are declared in `pyproject.toml`, with `aws`, `gemini`
  and `dev` extras.

### Removed

- The Streamlit frontend, its in-process session layer and legacy API
  schemas.
- Unused settings: `API_BASE_URL`, `SESSION_TTL_MINUTES`, `DATABASE_PATH`,
  `REPORTS_DIR`, `QUERY_TIMEOUT_SECONDS`.

## 0.x — development history

Before 1.0 the project (then *DataPilot AI*) was built in stages:

- **Core analyst** — CSV/Excel loading with encoding fallback, data
  profiling, a structured planner, templated SQL with an independent
  read-only validator, plan-driven metrics, grounded charts and reports, and a
  deterministic offline engine so tests need no API key.
- **Reliability** — synonym-aware column matching across schemas, ranking
  limits and sort direction, ambiguity detection, filter-value validation,
  scope classification, SQL self-repair, anomaly detection, and a curated
  business-term retrieval layer.
- **Evaluation** — a 65-case benchmark across two schemas, run against the
  real pipeline.
- **Platform** — a FastAPI service with SQLAlchemy metadata (SQLite or
  PostgreSQL) and Alembic, a storage abstraction over local disk and S3, an
  S3-triggered Lambda processor, CloudWatch logging, and Terraform for AWS.

See the git history for the detailed record.
