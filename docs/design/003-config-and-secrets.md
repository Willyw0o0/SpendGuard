# 003: Configuration and secrets

**Status:** Accepted, 2026-12-01

## Problem

Services need database passwords, a JWT signing key, and later an Anthropic API key and Snowflake credentials. These must never reach git. The same code must also run locally and against cloud targets.

## Options

1. **Hard coded defaults in code.** Easy, but secrets leak into git and differ per file.
2. **Environment variables from a `.env` file**, with a committed `.env.example` that holds safe placeholders.
3. **A secrets manager** (AWS Secrets Manager, Vault). Production grade, but needs an account or another service locally.

## Decision

Option 2 for local work. Every setting is an environment variable. Docker Compose reads `.env`. `.env` is in `.gitignore`. `.env.example` lists every variable with a comment and a safe default. Cloud deploys (Phase 9) read the same variable names from AWS Secrets Manager, so code does not change.

Target switches are plain variables: `WAREHOUSE_TARGET` (local or snowflake) and `ASSISTANT_MODE` (recorded or live).

## Tradeoffs

- **Gain:** Twelve factor style. Any service runs anywhere by changing variables.
- **Gain:** A test checks that every variable used in `docker-compose.yml` is in `.env.example`, so new settings cannot be forgotten.
- **Cost:** `.env` is plain text on disk. Acceptable for local placeholder values. Real keys belong in a secrets manager.
- **Cost:** pre-commit `detect-private-key` and a test catch obvious leaks, but not every secret format.
- **Revisit when:** the project deploys to a shared cloud environment.
