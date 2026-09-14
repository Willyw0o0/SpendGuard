# 007: Synthetic data design

**Status:** Accepted, 2026-12-01

## Problem

Every later phase (warehouse, dashboards, fraud model, DMAIC) depends on the generated data. If fraud is too easy to spot, model metrics mean nothing. If runs differ, tests and reports are not repeatable.

## Options

1. **Uniform random rows.** Easy, but no behavior to model, and fraud is trivially separable.
2. **Public fraud datasets** (for example Kaggle credit card fraud). Real signal, but anonymized features, no merchants or devices, and license limits.
3. **Behavior based simulator.** Users with habits, merchants with categories, fraud injected as patterns.

## Decision

Option 3, in `services/generator`.

- **Seeded.** One `random.Random(seed)` builds users, cards, and merchants. A second stream, seeded by seed and start time, builds transactions. Same inputs, same output, byte for byte. A new start time gives new transactions for the same users.
- **Normal behavior.** Each user has 4 favorite categories, a spend level, a home country, and a usual device. Amounts are log-normal per category. A daily rhythm thins events at night.
- **Fraud patterns** (default 2% of events, each event labeled):
  - velocity burst: 6 to 12 online purchases on one card within minutes, new device
  - impossible travel: a purchase at home, then the same card over 5,000 km away within an hour
  - unusual category: large night time spend in gift cards, crypto, wire transfer, or gambling
  - round amount testing: $1 to $5 test charges, then $500 to $2,500 round amounts
- **Decoys.** About 3% of legitimate purchases happen abroad, some utility bills are round, and refunds (1.5%) link to their purchase. These overlap with fraud signals on purpose.
- **Labels** go to a separate `fraud_labels` table, the way chargeback data arrives separately at a real issuer.

## Tradeoffs

- **Gain:** Fully repeatable. Tests assert exact properties of each pattern.
- **Gain:** Rich fields (merchant text, device, country) for features, embeddings, and dashboards.
- **Cost:** Patterns are known in advance, so a model can still learn them more easily than real fraud. The model card (Phase 6) states this limit.
- **Cost:** Changing the generator changes the data. Seeded rows already in a database then disagree with new code. Run `make reset` after generator changes.
- **Revisit when:** a public dataset with merchant level detail becomes available to benchmark against.
