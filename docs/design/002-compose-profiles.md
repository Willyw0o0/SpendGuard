# 002: Docker Compose profiles

**Status:** Accepted, 2026-12-01

## Problem

The finished stack has about 12 services: Postgres, Redpanda, the API, generator, consumer, scorer, Airflow, Prometheus, Grafana, Superset, the Go collector, and the web app. Airflow and Superset alone need several GB of memory. A student laptop often has 8 to 16 GB total. Developers also need to work on one part without starting everything.

## Options

1. **One Compose file, all services always on.** Simplest. Too heavy for many laptops.
2. **Several Compose files** (`docker-compose.yml`, `docker-compose.bi.yml`, and so on) combined with `-f`. Flexible but commands get long and files drift apart.
3. **One Compose file with profiles.** Core services have no profile and always start. Optional groups are tagged with a profile name.

## Decision

Option 3. Profiles: none (core data path), `tools`, `pipelines`, `telemetry`, `bi`, and `full`. Every optional service also lists `full`. `make up` starts core. `make up-full` starts everything. Every service has a health check, and `make up` waits for all of them.

## Tradeoffs

- **Gain:** One file to read. One command for each common case.
- **Gain:** The demo path (`make demo`) needs only the core profile, so it runs on small machines.
- **Cost:** Profile names must be kept in sync by hand. A test checks that every optional service includes `full`.
- **Cost:** `docker compose down` without `--profile full` leaves optional services running. The Makefile always passes it.
- **Revisit when:** the stack moves to Kubernetes, where Helm values would replace profiles.
