# Terraform — AWS infrastructure

Describes the production layout from [docs/deployment.md](../../docs/deployment.md#aws):

| File | Resources |
|---|---|
| `s3.tf` | Private data bucket — versioning, AES-256 encryption, public-access block, lifecycle rules, and an event notification that invokes the processor on `raw/` uploads |
| `lambda.tf` | `dataset_processor` function (Python) that profiles each upload |
| `rds.tf` | PostgreSQL metadata database — `db.t4g.micro`, 20 GB gp3, encrypted, 7-day backups |
| `iam.tf` | Least-privilege roles for the processor and the API service |
| `cloudwatch.tf` | Log groups for the API and the Lambda, 30-day retention |

## Validate (no AWS account needed)

```bash
terraform init -backend=false
terraform fmt -check
terraform validate
```

CI runs the same three commands on every push.

## Plan and apply

```bash
export AWS_REGION=us-east-1 AWS_PROFILE=your-profile
terraform plan
```

`terraform apply` creates billable resources — review the plan and the
variables in `variables.tf` (instance sizes, retention, names) first.
