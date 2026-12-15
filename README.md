<div align="center">

<img src="web/public/favicon.svg" width="56" height="56" alt="Veridex">

# Veridex

**Ask your data anything. See exactly how every answer was computed.**

Upload a spreadsheet, ask a question in plain English, and get an answer backed by
validated, read-only SQL — with the query, the rows, and every step in between.

[Live demo](https://veridex-jet.vercel.app) · [Architecture](docs/architecture.md) · [Deployment](docs/deployment.md) · [Design system](docs/design.md)

[![CI](https://github.com/raaixd/datapilot-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/raaixd/datapilot-ai/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab)
![React 19](https://img.shields.io/badge/react-19-149eca)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

<br>

<img src="docs/screenshots/answer.png" alt="An answer in Veridex: a one-sentence insight, headline figures, a bar chart and the option to inspect the SQL" width="100%">

</div>

## Why Veridex

Most "chat with your data" tools either let a model run arbitrary SQL against
your data, or let it read a sample and improvise numbers. Veridex is built so
that neither can happen:

- **Every number comes from an executed query you can inspect.** The model
  writes a plan and SQL; it never reports a figure itself. Totals, shares and
  changes are computed in code from the full result.
- **Safety is enforced in code, not in a prompt.** Only a single read-only
  `SELECT` over the uploaded table runs, with a row limit — every repair
  attempt is re-validated too.
- **Ambiguity gets a question, not a guess.** "Best-selling product" could
  mean revenue or units; "top regions" on data without a region column can't
  be answered. Veridex says so, and offers what it *can* answer instead.

## Features

<table>
<tr>
<td width="50%" valign="top">

**Ask in plain English**<br>
Rankings, comparisons, trends, period-over-period change, anomalies, missing
values and duplicates. Answers lead with a one-sentence insight and the
headline figures, with chart, table and SQL one click away.

</td>
<td width="50%" valign="top">

**Show the work**<br>
*How this answer was computed* expands into the full pipeline — scope check,
plan, SQL, validation, execution, any self-repairs — with timings and whether
a model was involved at each step.

</td>
</tr>
<tr>
<td><img src="docs/screenshots/trace.png" alt="The pipeline trace under an answer"></td>
<td><img src="docs/screenshots/clarify.png" alt="A clarification request with one-click options"></td>
</tr>
<tr>
<td valign="top">

**Profile on arrival**<br>
Every upload is typed, profiled and checked: completeness, distributions,
top values, outliers, duplicates and identifier columns, with quality
warnings surfaced wherever they affect an answer.

</td>
<td valign="top">

**Compile reports**<br>
Turn findings into a document with a dataset overview, data quality,
statistics and a full query audit trail. Export as Markdown, PDF or JSON.

</td>
</tr>
<tr>
<td><img src="docs/screenshots/profile.png" alt="The dataset profile view"></td>
<td><img src="docs/screenshots/report.png" alt="A compiled analytical report"></td>
</tr>
</table>

Also: light and dark themes, a command palette (<kbd>⌘</kbd> <kbd>K</kbd>),
keyboard-first input, CSV export of any result, responsive down to mobile,
and two bundled sample datasets with deliberately different schemas.

## Quick start

Requires Python 3.11+ and Node 20+.

```bash
git clone https://github.com/raaixd/datapilot-ai.git veridex && cd veridex
make install   # Python venv + web dependencies
make dev       # API on :8000, web app on http://localhost:5173
```

Click **Explore with sample data**, or upload any CSV or Excel file.

No API key is needed: by default Veridex runs a deterministic offline
engine. To use a hosted model, set a provider before starting:

```bash
export LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=sk-ant-...
```

Anthropic Claude, Google Gemini, Groq and local Ollama models are supported,
optionally as a primary/fallback pair — see
[docs/llm-providers.md](docs/llm-providers.md). Every setting is listed in
[`.env.example`](.env.example).

Or run the production build in Docker:

```bash
docker compose up --build   # http://localhost:8000
```

## How it works

```
question ─► scope check ─► plan ─► clarify? ─► SQL ─► validate ─► execute ─► metrics ─► chart ─► insight
                            LLM                LLM      code       code        code      code      LLM
```

1. **Scope check** refuses destructive or prompt-injection requests before
   anything else runs.
2. **Planning** turns the question into a structured plan — intent, metric,
   aggregation, grouping, filters, limit — checked against the real schema.
   Ambiguous plans stop here and ask.
3. **SQL** is generated from the plan and **validated in code**: one
   statement, read-only, known tables only, no system catalogs, enforced
   `LIMIT`.
4. **Execution** happens on a private copy of the dataset. Failed queries are
   classified and repaired, up to two times, each repair re-validated.
5. **Metrics, chart and insight** are derived from the full result. The
   narrative is written from computed metrics, never from raw rows.

Details, the data model and the API are in
[docs/architecture.md](docs/architecture.md).

## Deployment

| Target | |
|---|---|
| **Docker** | `docker compose up` — one container serves the API and the web app; data persists in a volume |
| **Vercel** | Deploys as-is from [`vercel.json`](vercel.json). State lives in `/tmp`, so it suits demos — the [live demo](https://veridex-jet.vercel.app) runs this way |
| **AWS** | S3 + S3-triggered Lambda profiling + RDS PostgreSQL + CloudWatch, described in [Terraform](infra/terraform) |

See [docs/deployment.md](docs/deployment.md).

## Development

```bash
make help      # list every task
make test      # backend test suite
make eval      # analytical evaluation benchmark
make lint      # ruff + ESLint + TypeScript
make check     # everything CI runs
```

| Path | |
|---|---|
| [`app/agents`](app/agents) | Orchestrator, planner, SQL generator and validator, scope classifier |
| [`app/llm`](app/llm) | Provider clients, prompts and the deterministic offline engine |
| [`app/data`](app/data), [`app/analytics`](app/analytics) | Loading, profiling, semantic typing, query execution, metrics |
| [`app/api`](app/api) | FastAPI routers and schemas under `/api/v1` |
| [`web/src`](web/src) | React app — `features/` per screen, `components/ui` primitives |
| [`eval`](eval) | The evaluation benchmark |
| [`infra/terraform`](infra/terraform), [`lambdas`](lambdas) | AWS infrastructure and the ingestion processor |

**Quality bar.** Around 400 backend tests, including adversarial ones: a
simulated malicious model that returns `DROP`/`DELETE`, prompt injection,
table-name injection, and concurrent access. The evaluation benchmark runs
65 questions across both sample schemas through the real pipeline and
currently passes all of them. CI runs lint, tests, the benchmark, the web
build and Terraform validation on every push.

## Limitations

- One dataset per question — no joins across uploaded files.
- Filters support equality on known categorical values ("…for the North
  region"); numeric ranges ("orders over $500") are not supported yet.
- The SQL validator is a careful tokenizer, not a full SQL parser.
- The offline engine is rule-based. It is there so the product runs and is
  testable without a key; phrasing far outside its patterns is better served
  by a hosted model.
- There is no authentication — deploy behind your own access control.

## Acknowledgements

Inspired by [AI-data-analyst](https://github.com/NeejiMed/AI-data-analyst) by
NeejiMed (MIT). Veridex is an independent implementation — see
[NOTICE.md](NOTICE.md).

## License

[MIT](LICENSE)
