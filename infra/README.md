# Deployment (AWS)

The Streamlit dashboard (`dashboard/`) runs as a Docker container on **AWS ECS Fargate** in
**us-east-1**, account `967172220875`. It reads the `gold` schema on RDS with a read-only user.

No passwords or keys are stored in this repo. The database login lives in AWS Secrets Manager;
each teammate's AWS keys live in their own `~/.aws/credentials`.

## What exists in AWS

| Resource | Name | Purpose |
|---|---|---|
| ECR repository | `nfl-dashboard` | Stores the Docker images (tag `latest`). AES-256 encryption |
| Secrets Manager secret | `nfl-dashboard/prod` | Key `GOLD_DB_URL` = `mysql+pymysql://dashboard_ro:<password>@<rds-host>:3306/gold` |
| MySQL user | `dashboard_ro` | `GRANT SELECT ON gold.*` only (read-only) |
| Security group | `nfl-dashboard-sg` | Inbound TCP 8501 from 0.0.0.0/0 (the dashboard) |
| Security group | `default` (RDS) | Inbound 3306 from `nfl-dashboard-sg` (rule "Dashboard on ECS") |
| ECS cluster | `nfl-cluster` | Fargate only |
| Task definition | `nfl-dashboard` | 0.5 vCPU, 1 GB, Linux/X86_64, port 8501, `GOLD_DB_URL` from the secret, health check on `/_stcore/health`, logs to CloudWatch `/ecs/nfl-dashboard` |
| IAM role | `ecsTaskExecutionRole` | Pulls the image from ECR; inline policy `read-nfl-dashboard-secret` allows `GetSecretValue` on `nfl-dashboard/prod` only |
| ECS service | `nfl-dashboard` | 1 task, public IP on, no load balancer |
| IAM group | `CloudNative-2026-NFL` | Team members (S3, RDS, PowerUser access) |

## Open the live dashboard

The service has no load balancer, so the address changes every time the task restarts.

1. ECS → Clusters → `nfl-cluster` → Services → `nfl-dashboard` → **Tasks** tab
2. Click the task that is **Running** → Networking → **Public IP**
3. Open `http://<public-ip>:8501` (health check: `http://<public-ip>:8501/_stcore/health` returns `ok`)

## Deploy a new version

The [CI/CD workflow](../.github/workflows/ci.yml) runs **test** and **build** on every
pull request and push to `main`. After both jobs succeed, a push to `main` also runs
**deploy** automatically. Pull requests do not deploy.

The deploy job assumes an AWS IAM role through GitHub OIDC, builds and pushes
`nfl-dashboard:latest` to ECR, then forces a new deployment of the `nfl-dashboard`
service in `nfl-cluster`.

### GitHub Actions setup

The repository must have an Actions secret named `AWS_DEPLOY_ROLE_ARN` containing
the ARN of the deployment role. The role must trust GitHub OIDC for this
repository's `main` branch and allow ECR login, image pushes to `nfl-dashboard`,
and ECS service updates for `nfl-cluster` / `nfl-dashboard` in `us-east-1`.
GitHub Actions uses temporary AWS credentials through OIDC.

### Automatic deployment

1. Merge the change to `main`.
2. In GitHub → **Actions** → **CI/CD**, check that **test**, **build**, and **deploy** succeed.
3. In ECS, wait for the replacement task to be **Running** and **Healthy**, then
   get its new public IP using the steps above.

The workflow finishes after requesting the ECS deployment; it does not wait for
the replacement task to become healthy. Confirm the task health and open the
dashboard before treating the deployment as complete.

### Manual fallback

To build, push, and deploy from your laptop:

1. Merge the change to `main`, then on your laptop: `git checkout main && git pull`
2. Open Docker Desktop
3. Run `bash infra/push_image.sh` (needs an AWS CLI profile with ECR push rights;
   defaults to `nfl-project`, or uses `AWS_PROFILE` if set)
4. ECS → `nfl-dashboard` service → **Update service** → tick **Force new deployment** → Update
5. Wait for the new task to be Running and get its new public IP

## Change the database password

1. MySQL Workbench (as admin): `ALTER USER 'dashboard_ro'@'%' IDENTIFIED BY '<new password>';`
   Use letters and numbers only: `@ : / # ? %` break the connection string.
2. Secrets Manager → `nfl-dashboard/prod` → Retrieve secret value → Edit → update `GOLD_DB_URL` → Save
3. ECS → service → Update service → **Force new deployment** (the app reads the secret only at startup)

## Logs and health

- Logs: ECS → service → **Logs** tab, or CloudWatch → Log groups → `/ecs/nfl-dashboard`
- Health: the task's container shows **Healthy** when `/_stcore/health` answers; ECS replaces the task if it fails 3 checks in a row
- If a task stops: open it → **Stopped reason**, then the Logs tab

## Run the container locally

```bash
docker build -t nfl-dashboard .
docker run --rm -p 8501:8501 \
  -v "$(pwd)/dashboard/.streamlit/secrets.toml:/app/.streamlit/secrets.toml:ro" \
  nfl-dashboard
```
Open http://localhost:8501. The `secrets.toml` file is lent to the container at run time and is
never copied into the image (`.dockerignore` excludes it).

## Cost (approximate, us-east-1)

| Item | Approx. per month |
|---|---|
| Fargate 0.5 vCPU / 1 GB, running all month | ~$18 |
| Public IPv4 address | ~$4 |
| Secrets Manager (1 secret) | ~$0.40 |
| ECR storage (~0.2 GB) | < $0.10 |
| RDS (existing, shared with the pipeline) | separate |

Pause the app to save money: Update service → Desired tasks **0** (set back to 1 before a demo).

## Cleanup (after grading)

```bash
aws ecs update-service --cluster nfl-cluster --service nfl-dashboard --desired-count 0 --region us-east-1 --profile nfl-project
aws ecs delete-service --cluster nfl-cluster --service nfl-dashboard --force --region us-east-1 --profile nfl-project
aws ecs delete-cluster --cluster nfl-cluster --region us-east-1 --profile nfl-project
aws ecr delete-repository --repository-name nfl-dashboard --force --region us-east-1 --profile nfl-project
aws secretsmanager delete-secret --secret-id nfl-dashboard/prod --region us-east-1 --profile nfl-project
```
Then in the console: deregister the `nfl-dashboard` task definition, delete the `nfl-dashboard-sg`
security group and the "Dashboard on ECS" rule on the RDS security group, and in MySQL run
`DROP USER 'dashboard_ro'@'%';`.

## Security notes

- The app uses a read-only MySQL user; the password is in Secrets Manager, never in code, the image, or Git
- The task execution role can read only this one secret
- ECR images are encrypted at rest
- Open item: the RDS security group still allows 3306 from 0.0.0.0/0 for team access; restrict to team IPs
