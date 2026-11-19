# SpendGuard API

Flask service with REST, GraphQL, JWT auth, and the stream consumer.

| Module | Job |
| --- | --- |
| `__init__.py` | App factory, JSON settings |
| `config.py` | Settings from environment variables |
| `schemas.py` | pydantic request validation |
| `auth.py` | Password hashing, JWT, `require_role` |
| `routes.py` | REST endpoints |
| `graphql_api.py` | GraphQL schema at `/graphql` |
| `repository.py` | Every SQL query |
| `events.py` | Publish to Redpanda |
| `consumer.py` | Read the topic, write Postgres, retries, DLQ |
| `rules.py` | Review queue rules |
| `migrate.py` + `migrations/` | Schema, topics, login accounts |

## Endpoints

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/health` | none | Liveness |
| POST | `/auth/login` | none | Returns a JWT |
| GET | `/auth/me` | any | Who am I |
| GET | `/users`, `/users/{id}` | any | Email masked for analysts |
| POST, PATCH | `/users`, `/users/{id}` | admin | |
| GET | `/cards`, `/cards/{id}` | any | Only last 4 digits returned |
| POST, PATCH | `/cards`, `/cards/{id}` | admin | PATCH sets status active or blocked |
| GET | `/merchants`, `/merchants/{id}` | any | |
| POST | `/merchants` | admin | |
| GET | `/transactions` | any | Filters: card_id, user_id, merchant_id, category, country, txn_type, review_status, model_alert, min_amount, max_amount, start, end, limit, offset. `sort`: newest (default), oldest, score |
| GET | `/transactions/{id}` | any | Includes fraud_score, model_version, model_alert, score_reasons, scored_at |
| GET | `/transactions/{id}/score` | any | Score, alert, threshold, and reasons with value, typical value, and impact. Asks the scorer; falls back to stored reason names (`details_from`) |
| POST | `/transactions` | admin | 202 Accepted, published to the stream |
| POST | `/transactions/{id}/review` | any | `{"decision": "approve" or "flag", "note": "..."}` |
| POST | `/graphql` | any | Queries: transactions (filter also takes modelAlert and sort), transaction, users, user, cards, merchants. Mutation: reviewTransaction. The portal review queue uses this |

## Try it

```bash
TOKEN=$(curl -s localhost:8000/auth/login -H 'content-type: application/json' \
  -d '{"username":"analyst","password":"change-me-analyst"}' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')

curl -s "localhost:8000/transactions?review_status=pending&limit=5" -H "Authorization: Bearer $TOKEN"

curl -s localhost:8000/graphql -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"query":"{ transactions(filter:{reviewStatus:\"pending\"}, limit:3) { total items { amount reviewReasons merchant { name } } } }"}'
```

Errors always look like `{"error": "validation_error", "message": "...", "details": [{"field": "amount", "message": "..."}]}`.
