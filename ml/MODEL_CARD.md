# Model card: SpendGuard fraud classifier

Version `random_forest-20261031`. Trained by `make train` on synthetic data. Full numbers: [reports/evaluation.md](reports/evaluation.md). Design: docs/design/020 and 021.

## What it does

Gives each card purchase a fraud score from 0 to 1. A score of **0.4368** or more is a model alert. The scorer (`services/scorer`) returns the score with up to 3 plain reasons, such as "tiny amount of $5 or less, often a card test". Refunds are not scored.

Intended use: rank purchases for analyst review and compare against the current rules. Not intended for automatic card blocks or any decision about a person without a human review.

## Data

- 61 days of synthetic purchases (Sept 1 to Oct 31, 2026) from `marts.fct_transactions`: 500 users, 47,016 purchases, 2.0% fraud. Labels come from the generator, which plants 4 fraud patterns: velocity bursts, impossible travel, card testing with small then round amounts, and unusual high risk categories at night.
- Split by time. Days 1 to 14 only build feature history. Train Sept 15 to Oct 14 (23,092 purchases, 456 fraud), validate Oct 15 to 22 (6,144, 125), test Oct 23 to 31 (6,943, 143).
- 16 features from the purchase and the cardholder's previous 90 days: amount, round or tiny amount, high risk category, foreign country, night, new device or category, card velocity (10 minutes, 1 hour), time and travel speed since the last purchase, amount versus the user's average, and history size. No names, emails, or card numbers.

## Metrics

Random forest (300 trees, balanced class weights), chosen over logistic regression and gradient boosting by validation PR AUC.

| Test days (Oct 23 to 31) | Model | Current rules | Isolation forest, same alert count |
| --- | --- | --- | --- |
| PR AUC | 0.963 | n/a | 0.828 |
| Precision | 89.9% | 26.7% | 75.7% |
| Recall | 93.0% | 62.2% | 78.3% |
| F1 | 0.914 | 0.374 | 0.770 |
| Alerts per day | 16.4 | 37.0 | 16.4 |

Confusion matrix on test: 133 fraud caught, 10 missed, 15 false alarms, 6,785 correct passes.

Threshold: the highest value of (fraud dollars caught minus $6.75 per review) on validation, capped at the 36.4 alerts per day the rules send today. The model sends less than half the alerts and catches more fraud.

Live check (first 3 days in production, Nov 1 to 3, 1,998 purchases, from `marts.mart_model_monitoring` after `make demo`): 52 model alerts, 47 of them fraud (90.4% precision), 47 of 49 fraud caught (95.9% recall). The rules sent 93 alerts with 27 fraud (29.0% precision, 55.1% recall).

## Limits

- **Synthetic data.** The generator's fraud is cleaner than real fraud, so these numbers are an upper bound. Real precision and recall would be lower.
- **Known patterns only.** The model learned 4 planted patterns. A new pattern (for example account takeover with normal amounts) would score low. The isolation forest is a partial backstop.
- **Short test window.** 9 test days and 143 fraud cases. One more or fewer catch moves recall by 0.7 points.
- **Leans on one feature.** High risk category alone drops PR AUC by 0.138 when shuffled. A fraudster who buys electronics instead of gift cards looks safer.
- **New users** have little history, so the 90 day features say little about them.
- **Reasons are approximate.** They show which single feature moves the score most, not how features combine.

## Risks

- **Missed fraud** (10 of 143 on test) costs money. The rules still run, so the model adds to them rather than replacing them.
- **False alarms** send legitimate customers to review. Foreign travelers and first time gamblers are flagged more often. The bias check to run before real use: alert rates by home country and by user age group, on real data.
- **Drift.** Fraud changes when fraudsters learn the rules. `mart_model_monitoring` tracks daily average score, alerts, precision, and recall against labels. Retrain when precision or recall drops 10 points below the test numbers, or monthly.
- **Outages.** If the scorer is down, the consumer stores the purchase without a score (fails open) and the `ScorerFailing` alert fires. Unscored purchases still pass the rules.
- **Label delay.** Real fraud labels arrive weeks later through chargebacks. Live precision and recall here use generator labels, which are instant.

## How to retrain

`make demo` (or `make history` then `make pipeline`), then `make train`, then `docker compose up -d --build scorer`. Commit `ml/models/`, `ml/reports/`, and update this card. `ml/tests/test_model_artifact.py` fails if the card and the metrics disagree.
