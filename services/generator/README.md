# SpendGuard Generator

Seedable synthetic card transactions with labeled fraud. Design notes: [docs/design/007-synthetic-data-design.md](../../docs/design/007-synthetic-data-design.md).

| Module | Job |
| --- | --- |
| `reference.py` | Countries, categories, merchant name parts |
| `generator.py` | Users, cards, merchants, normal spend, 4 fraud patterns |
| `geo.py` | Distance for impossible travel |
| `client.py` | API client with retries |
| `__main__.py` | CLI |

## Commands

```bash
# Files only, no services needed
python -m spendguard_generator file --count 1000 --out-dir data/sample

# Through the running API (make up first)
docker compose run --rm generator seed
docker compose run --rm generator stream --count 500 --rate 0

# A new batch for the same users: change the start time
docker compose run --rm generator --start 2026-12-01T00:00:00+00:00 stream --count 500
```

Same `--seed` and `--users` always give the same users, cards, and merchants. Same `--start` too gives the same transactions.
