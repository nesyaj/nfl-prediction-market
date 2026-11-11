# AWS setup: what we need and how it connects

A teammate manages AWS. This page lists what to collect from them and how the pipeline uses it. Nothing here should contain actual passwords or keys.

## How the pieces connect

```
Your laptop (pipeline scripts)
   |-- AWS profile (access keys in ~/.aws/credentials) --> S3 bucket (bronze raw files)
   |-- MySQL user + password (in .env) ----------------> RDS MySQL (silver and gold tables)
```

- **S3** stores raw files. The script authenticates with AWS access keys, read from a named profile on your laptop, so the keys never appear in code.
- **RDS MySQL** is a normal MySQL server hosted by AWS. The script connects with a MySQL username and password, the same way MySQL Workbench does. It does not need AWS keys.

## Checklist to get from the AWS teammate

### S3
- [ ] Bucket name (earlier test used `nfl-polymarket-2026`)
- [ ] Region (earlier test used `us-east-1`)
- [ ] Folder layout already created (earlier test used `Bronze/`). Are there `Silver/` or other folders?
- [ ] Which access keys to use, and confirmation they allow list, read, and write on this bucket

### RDS MySQL
- [ ] Endpoint (host name ending in `.rds.amazonaws.com`) and port (usually 3306)
- [ ] Database (schema) name to use
- [ ] Username and password for the pipeline. Ideally a separate MySQL user from the admin account.
- [ ] MySQL version. Run `SELECT VERSION();` in Workbench. Needs 8.0.18 or newer for `EXPLAIN ANALYZE`.
- [ ] Are there existing tables from earlier tests? (`SHOW TABLES;`)
- [ ] Instance size and whether it is stopped automatically (cost)

## One-time laptop setup (Phase 1)

We will walk through this when the first script is written:

1. Install the AWS CLI, then run `aws configure --profile nfl-project` and paste the access key ID, secret key, and region when prompted. This saves them to `~/.aws/credentials`, outside the repo.
2. Test with `aws s3 ls s3://<bucket-name> --profile nfl-project`.
3. Copy `.env.example` to `.env` and fill in the MySQL values.

## Getting the bronze data (teammates)

Bronze data is not in GitHub (`data/` is gitignored). S3 is the shared copy. After steps 1 and 2 above, from the repo root:

```
bash scripts/pull_bronze.sh              # everything, about 3.3 GB
bash scripts/pull_bronze.sh nflverse     # or just one subfolder
```

Files land in `data/bronze/Bronze`, where the pipeline expects them. Rerun anytime to get new files. Jaysen runs the API pulls and uploads with `bash scripts/sync_bronze.sh` (D-023), so teammates only download.

## Parked for later (D-011)

- Each teammate should have their own IAM user or role instead of shared keys.
- Pipeline permissions limited to this bucket only.
- RDS moved to a private subnet; remove any `0.0.0.0/0` inbound rule.
- Passwords moved to AWS Secrets Manager.
- Budget alarm and a teardown command.
