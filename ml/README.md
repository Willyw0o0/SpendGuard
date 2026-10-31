# ml

Fraud model training and merchant categorization. Reads the warehouse marts as the read only `bi_reader` login.

| File | What it does |
| --- | --- |
| `spendguard_ml/features.py` | The 16 features. Used by training and by the scorer, so both compute the same numbers. |
| `spendguard_ml/data.py` | SQL that loads purchases and merchants from `marts`. |
| `spendguard_ml/train.py` | Time split, three models, threshold, isolation forest, reports, model file. |
| `spendguard_ml/evaluate.py` | Precision, recall, PR AUC, net value, threshold choice. |
| `spendguard_ml/explain.py` | Top reasons for one score (each feature set to its median, see how far the score drops). |
| `spendguard_ml/merchants.py` | Sentence embeddings for merchant descriptions: clusters, zero-shot, nearest neighbors. |
| `spendguard_ml/geo.py` | Country centers and distance, for the travel speed feature. |
| `models/` | The trained model (`fraud_model.joblib`) and its summary (`fraud_model.json`). Committed, under 2 MB. |
| `reports/` | `evaluation.md`, `metrics.json`, `merchant_categories.md`, `merchant_predictions.csv`. Generated. |
| `MODEL_CARD.md` | Data, metrics, limits, risks. |

## Run

```bash
make demo          # stack, 61 days of history, live stream, warehouse
make train         # writes models/ and reports/ (about 15 seconds)
docker compose up -d --build scorer   # serve the new model
```

Merchant embeddings need PyTorch and download a 90 MB model once:

```bash
pip install -r ml/requirements-nlp.txt
make merchants
```

`EMBEDDING_MODEL` (in `.env`) can name another sentence-transformers model or a local folder.

## Tests

`pytest ml/tests` needs no database. It covers feature windows and leakage, training and serving parity, threshold choice, reasons, the merchant pipeline with a fake embedder, and that the committed model, metrics, and model card agree.
