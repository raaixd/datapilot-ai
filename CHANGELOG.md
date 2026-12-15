# Changelog

All notable changes to Veridex. Versions follow [Semantic Versioning](https://semver.org).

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
