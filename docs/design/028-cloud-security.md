# 028: Cloud security: one KMS key, narrow roles, and written exceptions

**Status:** Accepted, 2026-12-01

## Problem

The AWS version moves card transactions (hashed card numbers, masked names) and holds a database password and the PII salt. It must be private, encrypted, and least privilege, and a scanner should prove it rather than a reviewer's memory.

## Options

1. **Encryption:** AWS managed keys (free, but each service has its own key, and some cannot be shared, for example CloudWatch alarms cannot publish to a topic encrypted with the AWS managed SNS key); or one customer managed key per environment ($1 a month).
2. **IAM:** broad managed policies; or one role per service with inline policies scoped to exact ARNs and prefixes.
3. **Proving it:** manual review; or checkov in CI with any exception written next to the resource.

## Decision

- **One customer managed key per environment** (`modules/kms`), rotated yearly. It encrypts the bucket (with an S3 bucket key to cut KMS calls), both secrets, all three log groups, the Lambda environment, the SNS topic, and Glue output, logs, and bookmarks. The key policy allows the account, CloudWatch Logs for this account's log groups, and CloudWatch alarms. Building this fixed a real bug in the first draft: alarms were pointed at a topic they could not publish to.
- **Roles:** one per service. The Lambda may read and write `raw/` and `state/` and read its two secrets. Glue may read `raw/` and `scripts/` and write `curated/`. Step Functions may invoke one function, run one Glue job, and publish to one topic. Every trust policy checks `aws:SourceAccount`. `*` resources appear only where AWS supports nothing narrower (X-Ray, log delivery), each with a comment. Terraform tests enforce no wildcard actions.
- **Secrets** are created empty by Terraform and filled once with the CLI, so values never enter Terraform state or Git. The PII salt reaches the Lambda through Secrets Manager, not an environment variable (a test checks this).
- **checkov in CI:** 133 checks pass. 12 are accepted, each skipped in the code with its reason:

| Check | Where | Reason |
| --- | --- | --- |
| Access logging (CKV_AWS_18) | lake, state bucket | Needs another bucket. Planned: CloudTrail S3 data events |
| Cross region replication (CKV_AWS_144) | lake, state bucket | raw/ can be rebuilt from RDS; state is versioned |
| S3 event notifications (CKV2_AWS_62) | lake, state bucket | Nothing consumes them |
| Secret rotation (CKV2_AWS_57) | DSN, salt | DSN rotation needs an RDS rotation Lambda (planned). The salt must never rotate: a new salt changes every card hash |
| Lambda DLQ (CKV_AWS_116) | extract | Called synchronously with retries; async calls use an on_failure destination |
| Lambda code signing (CKV_AWS_272) | extract | Needs a signer profile and signed builds (planned) |
| Full execution logging (CKV_AWS_285) | state machine | ERROR level without execution data on purpose, so rows never reach logs |
| Scheduler CMK (CKV_AWS_297) | schedule | Its input is a list of table names |

## Tradeoffs

- The KMS key adds a dependency: if its policy is wrong, everything that uses it fails. The key policy is tested, and the root account statement keeps it recoverable.
- Deploy roles (bootstrap) use service wildcards such as `lambda:*`, limited to resources named `spendguard-<env>-*`. Listing every action Terraform needs is fragile across provider upgrades. The name scope is the real boundary, and the prod role cannot touch dev (tested).
- Scanner exceptions can hide real gaps. Each one has a reason a reviewer can disagree with, and a test fails if a skip has no reason.
