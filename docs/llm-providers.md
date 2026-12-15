# Language model providers

Veridex uses a language model for three narrow jobs: turning a question into a structured **plan**, turning that plan into **SQL**, and writing a short **insight** from the computed result. Everything around those calls — scope checks, plan validation, SQL validation, execution, metrics — is deterministic code. Swapping providers changes how well questions are understood, never what is allowed to run.

## The offline engine (default)

`LLM_PROVIDER=mock` runs a deterministic, schema-aware engine that needs no network and no key. It understands the common analytical shapes — totals, rankings ("top 5 regions by revenue"), comparisons, monthly trends, period-over-period change, anomalies, missing values, duplicates — using the same synonym-aware column matcher the rest of the pipeline uses, so it works on schemas it has never seen.

It is what the test suite, the evaluation benchmark and the hosted demo use. The UI labels it as the "Offline engine" so a deterministic answer is never presented as a model's.

## Hosted and local models

Set the provider and its key in `.env` (see `.env.example`):

| Provider | `LLM_PROVIDER` | Required | Model setting |
|---|---|---|---|
| Anthropic Claude | `anthropic` | `ANTHROPIC_API_KEY` | `LLM_MODEL` (e.g. `claude-sonnet-5-5`) |
| Google Gemini | `gemini` | `GEMINI_API_KEY` | `GEMINI_MODEL` |
| Groq | `groq` | `GROQ_API_KEY` | `LLM_MODEL` (e.g. `llama-3.3-70b-versatile`) |
| Ollama (local) | `ollama` | a running Ollama server at `OLLAMA_BASE_URL` | `LLM_MODEL` (e.g. `llama3.1`) |

A missing key fails fast at startup with a clear message rather than at the first question.

### Primary / fallback chain

For production you can pair two providers. If the primary raises (rate limit, outage, timeout), the same call is retried on the fallback and the fallback is counted on the status page.

```bash
PRIMARY_LLM_PROVIDER=gemini
FALLBACK_LLM_PROVIDER=groq
```

## What a model is never trusted with

- **Running anything.** Generated SQL is checked in code by `app/agents/sql_validator.py`: exactly one `SELECT` (or `WITH … SELECT`) statement, no write/DDL keywords, no `PRAGMA`/`ATTACH`/file functions, no system catalogs, no `UNION`, only tables that exist in the loaded schema, and a `LIMIT` injected when missing. Anything else is rejected before it reaches the database.
- **Numbers.** Metrics are computed from the returned rows by `app/analytics/metrics.py`. The insight prompt only receives those rows and metrics and is instructed not to introduce any other figure.
- **Deciding what's in scope.** Out-of-scope, ambiguous and unsafe questions are classified before any model call.
- **Repairs.** When a query fails at execution time, the error is fed back for at most `MAX_SQL_REPAIR_ATTEMPTS` (default 2) corrections — and every corrected query goes through the same validator again.
