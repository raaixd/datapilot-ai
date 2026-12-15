# Deployment

Veridex ships as one service: the FastAPI app serves both the API and the
built web app. Pick the target that fits.

| Target | State | Best for |
|---|---|---|
| [Local](#local) | `data/` on disk | Development |
| [Docker](#docker) | named volume | Self-hosting, a single VM |
| [Vercel](#vercel) | `/tmp` — **ephemeral** | Public demos |
| [AWS](#aws) | S3 + RDS PostgreSQL | Production |

Configuration is environment variables only; see
[`.env.example`](../.env.example) for every option and its default.

## Local

```bash
make install     # Python venv + web dependencies
make dev         # API on :8000 and web app on :5173, both hot-reloading
```

`make serve` builds the web app and serves everything from a single process
on <http://localhost:8000>, which is exactly what the container runs.

## Docker

```bash
docker compose up --build                       # or: make docker
LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=… docker compose up --build
```

The image is a multi-stage build — Node builds the web app, then a slim
Python 3.12 image runs it as a non-root user with a health check on
`/health`. Projects, datasets and reports persist in the `veridex-data`
volume.

Compose only passes the variables listed under `environment` in
[`docker-compose.yml`](../docker-compose.yml) (`LLM_PROVIDER`, `LLM_MODEL`,
the provider keys, `OLLAMA_BASE_URL`, `LOG_LEVEL`) into the container; add
any other setting there first.

To use PostgreSQL instead of the bundled SQLite metadata store, add
`DATABASE_URL=postgresql+psycopg2://user:pass@host:5432/veridex` to that
`environment` block (the image includes the driver).

## Vercel

The repository deploys to Vercel as-is: [`vercel.json`](../vercel.json)
builds the web app as static assets and runs the API as a single Python
function ([`api/index.py`](../api/index.py)).

```bash
npx vercel deploy --prod
```

Set `LLM_PROVIDER` and a provider key in the project's environment variables
to use a hosted model; without them the deployment runs the offline engine.

**State is ephemeral.** Serverless functions can only write to `/tmp`, so on
Vercel the metadata database and uploaded files live there. They survive
while an instance stays warm and vanish when it is recycled; separate
instances don't share state. The app detects this, labels itself a public
demo and says so on the home and status pages. For durable state, point
`DATABASE_URL` at a managed PostgreSQL database and use S3 storage
(`LOCAL_MODE=false`), or deploy with Docker.

Vercel caps a function's request body at 4.5 MB, so on Vercel
`MAX_UPLOAD_MB` defaults to 4 instead of 50. The web app reads the limit from
`/api/v1/health` and stops an oversized file before uploading it.

The function bundle installs the core dependencies declared in
[`pyproject.toml`](../pyproject.toml); the AWS and Gemini SDKs are optional
extras that aren't needed there.

## AWS

[`infra/terraform`](../infra/terraform) describes a serverless production
layout:

```
            Users ──► API (container: ECS Fargate / App Runner)
                         │            │
                         ▼            ▼
                 S3 (raw/, metadata/,   RDS PostgreSQL
                 reports/; encrypted,   (metadata)
                 versioned, private)        ▲
                         │                  │
             s3:ObjectCreated (raw/)        │ status: PROCESSING → READY / FAILED
                         ▼                  │
                 Lambda: dataset_processor ─┘
                 profiles the file, writes profile.json + semantic_schema.json

                 CloudWatch Logs: API and Lambda, 30-day retention
```

- **S3** — private bucket with versioning and AES-256 encryption. Uploads
  land in `raw/{project_id}/{dataset_id}/`; an event notification triggers
  the processor.
- **Lambda** ([`lambdas/dataset_processor`](../lambdas/dataset_processor/handler.py))
  — runs the same profiler and semantic-schema code as the API, without
  model calls, and is safe to re-run on the same upload.
- **RDS PostgreSQL** — the metadata store (`db.t4g.micro`, encrypted, with
  automated backups). The API uses connection pooling with pre-ping and
  recycling.
- **IAM** — least privilege: the processor can read only `raw/*` and write
  only `metadata/*` and `processed/*`; the API role is scoped to the bucket,
  the database and its log group.
- **CloudWatch** — structured JSON logs from the API
  (`CLOUDWATCH_ENABLED=true` with `LOCAL_MODE=false`) and the Lambda.

Run the API with `LOCAL_MODE=false`, `AWS_S3_BUCKET`, `AWS_REGION` and a
PostgreSQL `DATABASE_URL`. `requirements.txt` (and therefore the Docker
image) already includes `boto3`, `watchtower` and the PostgreSQL driver.

Validate the configuration without touching an AWS account:

```bash
cd infra/terraform
terraform init -backend=false
terraform fmt -check
terraform validate
```

The Terraform has been validated, not applied. `terraform plan` needs AWS
credentials; `terraform apply` creates billable resources.

## Health and readiness

| Endpoint | Purpose |
|---|---|
| `GET /health` | Liveness, version, active model and storage backends |
| `GET /api/v1/ready` | Readiness — checks the metadata database and object storage (503 if either is down) |
| `GET /api/v1/metrics` | In-process request counts, error rate and latency percentiles |
