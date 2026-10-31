# scorer

Fraud scoring API. The stream consumer calls it once per purchase. Design: docs/design/021-scorer-service.md.

## API

`POST /score` with the transaction fields the consumer has (`transaction_id`, `card_id`, `user_id`, `amount`, `category`, `country`, `device`, `occurred_at`, `txn_type`).

```json
{
  "transaction_id": "166b8fe0-8eab-416f-96e9-2491ea5b221c",
  "score": 0.9439,
  "is_alert": true,
  "threshold": 0.4368,
  "model_version": "random_forest-20261031",
  "reasons": [
    {"feature": "card_small_txns_1h", "description": "tiny purchases on this card in the previous hour",
     "value": 1.0, "typical": 0.0, "impact": 0.3155},
    {"feature": "is_small_amount", "description": "tiny amount of $5 or less, often a card test",
     "value": 1.0, "typical": 0.0, "impact": 0.2612}
  ]
}
```

`impact` is how far the score drops when that feature is set to its `typical` (training median) value. The consumer stores the reason feature names in `transactions.score_reasons`.

Refunds get `"score": null`. Bad input gets 400 with the field errors. `GET /health` and `GET /metrics` (Prometheus) are also served.

## How it works

1. Read the user's purchases from the last 90 days from the app database (read only connection).
2. Add the new purchase and call `spendguard_ml.features.compute_features`, the same function training uses.
3. Score with the model in `ml/models/fraud_model.joblib` (copied into the image at build time).
4. For scores of 0.1 or more, find up to 3 reasons that each move the score by more than 0.01.

| File | What it does |
| --- | --- |
| `spendguard_scorer/__init__.py` | Flask app, input checks, metrics. |
| `spendguard_scorer/model.py` | Loads the model file, scores one purchase. |
| `spendguard_scorer/history.py` | SQL for the user's history and home country. |
| `gunicorn.conf.py` | 1 worker, 4 threads, port 8100, JSON logs. |

## Metrics

- `spendguard_scorer_requests_total{outcome}`: scored, not_scored (refunds), invalid, error.
- `spendguard_scorer_alerts_total`: scores at or above the threshold.
- `spendguard_scorer_duration_seconds`: time per request.

The consumer side counts `spendguard_scorer_calls_total{outcome}` (scored, skipped, failed). If the scorer fails, the consumer stores the purchase without a score and the `ScorerFailing` alert fires.

## Run and test

`make up` starts it on port 8100. `pytest services/scorer/tests` needs no database.
