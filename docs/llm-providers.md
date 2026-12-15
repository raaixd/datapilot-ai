# Language model providers

Veridex uses a language model for three narrow jobs: turning a question into a structured **plan**, turning that plan into **SQL**, and writing a short **insight** from the computed result. Everything around those calls — scope checks, plan validation, SQL validation, execution, metrics — is deterministic code. Swapping providers changes how well questions are understood, never what is allowed to run.

## The offline engine (default)

`LLM_PROVIDER=mock` runs a deterministic, schema-aware engine that needs no network and no key. It understands the common analytical shapes — totals, rankings ("top 5 regions by revenue"), comparisons, monthly trends, period-over-period change, anomalies, missing values, duplicates — using the same synonym-aware column matcher the rest of the pipeline uses, so it works on schemas it has never seen.

It is what the test suite, the evaluation benchmark and the hosted demo use. The UI labels it as the "Offline engine" so a deterministic answer is never presented as a model's.

## Hosted and local models

Set the provider and its key as environment variables (see `.env.example`; the app does not load a `.env` file by itself):

| Provider | `LLM_PROVIDER` | Required | Model setting |
|---|---|---|---|
| Anthropic Claude | `anthropic` | `ANTHROPIC_API_KEY` | `LLM_MODEL` (default `claude-sonnet-5-5`) |
| Google Gemini | `gemini` | `GEMINI_API_KEY` | `GEMINI_MODEL` (default `gemini-2.0-flash`) |
| Groq | `groq` | `GROQ_API_KEY` | `LLM_MODEL`; `llama-3.3-70b-versatile` when unset or a Claude model name |
| Ollama (local) | `ollama` | a running Ollama server at `OLLAMA_BASE_URL` (default `http://localhost:11434`) | `LLM_MODEL` — set it (e.g. `llama3.1`); the default is a Claude model name |

The client is built once per process, the first time a dataset is opened for analysis — not at startup. A missing key fails that request, and the error naming the missing variable is logged.

### Primary / fallback chain

For production you can pair two providers. If the primary raises (rate limit, outage, timeout), the same call is retried on the fallback an `llm_fallback_triggered` event is logged, and the fallback is counted in `GET /api/v1/metrics` (shown on the status page). `PRIMARY_LLM_PROVIDER` defaults to `LLM_PROVIDER`; no fallback is used when the primary is `mock`, and a fallback that can't be built (e.g. a missing key) is skipped with a warning.

```bash
PRIMARY_LLM_PROVIDER=gemini
FALLBACK_LLM_PROVIDER=groq
```

## What a model is never trusted with

- **Running anything.** Generated SQL is checked in code by `app/agents/sql_validator.py`: exactly one `SELECT` (or `WITH … SELECT`) statement, no write/DDL keywords, no `PRAGMA`/`ATTACH`/file functions, no system catalogs, no `UNION`, only tables that exist in the loaded schema, and a `LIMIT` injected when missing. Anything else is rejected before it reaches the database.
- **Numbers.** Metrics are computed from the returned rows by `app/analytics/metrics.py`. The insight prompt only receives the question, the executed SQL, the first 10 result rows and those metrics, and is instructed not to introduce any other figure.
- **Deciding what's in scope.** Out-of-scope, ambiguous and unsafe questions are classified before any model call.
- **Repairs.** When a query fails at execution time, the error is fed back for at most `MAX_SQL_REPAIR_ATTEMPTS` (default 2) corrections — and every corrected query goes through the same validator again.
