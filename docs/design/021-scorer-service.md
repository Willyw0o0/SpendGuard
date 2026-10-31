# 021: Serving the model in a scorer service that fails open

**Status:** Accepted, 2026-12-01

## Problem

Every live purchase needs a fraud score and reasons, stored with the transaction so the warehouse and analysts see them. The scoring must not slow down or break the main path: a model bug should never stop transactions from being recorded.

## Options

1. **Load the model inside the consumer.** No network hop, but the consumer then ships scikit-learn and the model file, and every model change redeploys ingestion.
2. **Score in a batch job** after the warehouse load. Simple, but scores arrive minutes late and the review queue cannot use them.
3. **A small scoring API** that the consumer calls once per purchase.

## Decision

Option 3. `services/scorer` is Flask behind gunicorn (1 worker, 4 threads). `POST /score` takes the transaction, reads the user's last 90 days from the app database with a read only connection, builds features with the shared function (design 019), and returns the score, whether it passes the threshold, the model version, and up to 3 reasons. Refunds return no score.

The consumer calls the scorer once per message, before the database retry loop, with a 2 second timeout. If the scorer is down or slow, it **fails open**: the transaction is written without a score and `spendguard_scorer_calls_total{outcome="failed"}` goes up. The `ScorerFailing` alert fires when more than 5 calls fail in 10 minutes. Scores, the alert flag, reasons, model version, and scoring time are new columns (migration 002). They flow to `marts.fct_transactions`, and `marts.mart_model_monitoring` tracks daily score averages, alerts, and precision against labels.

## Tradeoffs

- Failing open means some fraud may pass unscored during an outage. Failing closed would block real purchases instead. The alert keeps the gap short.
- One extra network call per purchase (about 50 ms here). The consumer is the bottleneck in the demo, which now waits for it to catch up.
- The model file is baked into the scorer image. A new model means a rebuild, which is simple and traceable. A model registry (MLflow) would allow swaps without rebuilds.
- Rules still decide the review queue. The model score is stored next to them so the team can compare both on the same live data before switching.
