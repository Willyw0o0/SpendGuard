# 019: Training history and one feature function for training and serving

**Status:** Accepted, 2026-12-01

## Problem

The fraud model needs weeks of labeled history. The demo stream is 2,000 transactions over 3 days, about 40 fraud cases. That is too little to train on or to judge a model with. The model also needs features such as "purchases on this card in the last hour". If training computes them one way and the scorer another way, the model sees different numbers in production than it learned from (training serving skew), and nothing fails loudly.

## Options

History:

1. **Stream 48,000 events** through the API and Redpanda. Real path, but slow, and it tests nothing new.
2. **Generate features directly** in a notebook, outside the app. Fast, but the data never passes the app's validation or rules.
3. **Bulk backfill** a JSON Lines file into the app database with the consumer's own code.

Features:

1. **SQL features in dbt** for training, Python for serving. Two code paths.
2. **A feature store** (Feast). Solves skew, but adds a service to run and learn.
3. **One pandas function** used by both training and the scorer.

## Decision

History: option 3. `generator history` writes the 61 days before the live start (Sept 1 to Oct 31) with the same seed, so the same users and cards. `spendguard_api.backfill` runs every line through `parse_event`, the review rules, and the idempotent insert. Only Kafka is skipped. A rerun inserts nothing. History rows are not scored: the model "launches" on Nov 1.

Features: option 3. `ml/spendguard_ml/features.py` `compute_features()` takes purchases and returns 16 features. Each feature only looks at earlier purchases (time windows with `closed='left'`) of the same card or user within 90 days. Training calls it on all history. The scorer calls it on one user's last 90 days plus the new purchase. A test (`test_training_and_serving_give_the_same_features`) checks both paths give identical numbers.

## Tradeoffs

- The backfill writes to the app database directly. That is fine for a one time history load. It is not how live data should arrive.
- pandas recomputes windows for each scored purchase (about 50 ms). Fine for this volume. At scale, keep running aggregates per card in Redis or a feature store.
- The 90 day window must match in both places. It is one constant, `HISTORY_WINDOW`.
- The model trains from the warehouse marts (tested, no PII) as the read only `bi_reader` login. The scorer reads history from the app database, because the warehouse loads every few minutes and a scorer needs current data.
