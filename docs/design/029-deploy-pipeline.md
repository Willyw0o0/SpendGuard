# 029: Deploy pipeline: OIDC, one plan per approval, dev before prod

**Status:** Accepted, 2026-12-01

## Problem

CI must lint, test, build images, and validate Terraform. Deploys to dev and prod must wait for a person, and prod must never run before dev. The repository has no remote yet, so all of this has to be correct before it ever runs.

## Options

1. **AWS credentials in GitHub:** long lived access keys as secrets; or OIDC, where GitHub issues a short lived token per job and an IAM role trusts it.
2. **Approval:** a manual `workflow_dispatch` input; or GitHub environments with required reviewers.
3. **What gets applied:** `terraform apply -auto-approve`; or `plan -out` then `apply` of that saved plan.

## Decision

- **CI (`ci.yml`)** gains two jobs. `terraform`: `make tf-check` (fmt, validate, mocked tests), `make tf-scan` (checkov), and a Lambda package build that is imported on Python 3.12. `images`: builds every image in `docker-compose.yml`. A test fails if a new Dockerfile is added to Compose but not to this list.
- **Deploy (`deploy.yml`)** starts only when CI passed on `main`, or by hand. `package` builds the Lambda zip once and pushes the six service images to GitHub Container Registry tagged with the commit. `deploy-dev`, then `deploy-prod` (which `needs` dev), each call the reusable `terraform-apply.yml`.
- **Approval** is the GitHub environment (`dev`, `prod`) with required reviewers. The same environment name is inside the OIDC token, and each AWS deploy role only trusts its own environment. Skipping the approval would also mean no credentials.
- **The job applies the plan it just made** (`-out` then `apply <file>`), never `-auto-approve`. The plan is printed in the job summary.
- `concurrency: deploy` with no cancelling, so two applies never race on the state.

## Tradeoffs

- The reviewer approves before the plan is made, so they approve the commit, not the plan text. A stricter setup plans in an unprotected job and applies after approval. That needs a second OIDC subject per environment. Revisit with a team.
- Required reviewers on a private repository need a paid GitHub plan. On the free plan, make the repository public or replace the gate with `workflow_dispatch` only.
- Images are pushed but nothing in AWS runs them yet. They are ready for a container host (ECS or similar), listed as next work.
- The workflows were checked with actionlint and pytest, never run on GitHub. The first real run may still find a setting that only exists there.
