# assistant

Ask questions about SpendGuard in plain English. The assistant writes read only SQL on the warehouse marts through Claude tool use, runs it, and answers with the numbers and the SQL. Design: docs/design/023, 024, 025.

## Modes

| Mode | What answers | Needs |
| --- | --- | --- |
| `recorded` (default) | Saved responses from `recordings/`, replayed in order. The tools still run on the real warehouse. | Nothing. Tests and CI use this. |
| `live` | The Anthropic API (`claude-opus-5-5` by default) | `ANTHROPIC_API_KEY` in `.env` |

The recordings in this repo are **scripted**, not recorded: the build had no API key, so the AI coding assistant wrote them in the API's format (see AI_USAGE.md). In recorded mode the eval checks the code, not the model.

## Run

```bash
make demo                                          # stack plus warehouse data
make ask Q="What is the overall fraud rate?"       # one question
make assistant-eval                                # 37 questions, writes reports/eval_report.md
```

With an API key (costs a few dollars for the full eval on Opus):

```bash
make ask Q="Which merchant has the most refunds?" MODE=live
make assistant-eval MODE=live ARGS=--record        # real accuracy, and real recordings replace the scripted ones
```

The API runs in Docker Compose on port 8200. Log in to the main API first:

```bash
TOKEN=$(curl -s -X POST localhost:8000/auth/login -H 'content-type: application/json' \
  -d '{"username": "analyst", "password": "<ANALYST_PASSWORD>"}' | jq -r .access_token)
curl -s -X POST localhost:8200/ask -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"question": "How many cardholders do we have?"}'
```

`GET /questions` lists what recorded mode can answer. `GET /metrics` serves Prometheus metrics.

## Files

| File | What it does |
| --- | --- |
| `spendguard_assistant/agent.py` | The tool use loop. Question in, answer with SQL, rows, and steps out. |
| `spendguard_assistant/tools.py` | The three tool definitions and the code that runs them. |
| `spendguard_assistant/db.py` | Database access as `assistant_reader`: list tables, describe a table, run a query with a row limit. |
| `spendguard_assistant/guard.py` | Parses the SQL and rejects anything but one SELECT on marts. |
| `spendguard_assistant/llm.py` | Live API calls, replay, and recording. |
| `spendguard_assistant/prompts.py` | The system prompt. |
| `spendguard_assistant/evaluate.py` | Runs the eval, compares rows with gold queries, writes the report. |
| `spendguard_assistant/scripted.py` | Builds the scripted recordings from `eval/scripted.yaml`. |
| `spendguard_assistant/server.py` | Flask API for the portal chat. |
| `eval/questions.yaml` | 37 questions with gold SQL. |
| `eval/scripted.yaml` | The scripted model behavior for recorded mode. |
| `recordings/` | One JSON file per question. |
| `reports/` | `eval_report.md`, `eval_results.json`. Generated. |

## Safety

The database is the boundary: `assistant_reader` can only read `marts`, every query stops after 5 seconds, and temp files are capped. The SQL guard gives the model clear errors before a query reaches the database. The row limit is applied by the database through a wrapping `LIMIT`. Tests in `tests/test_db.py` connect without the guard and prove the database still refuses writes, PII, and long queries.

## Tests

`pytest assistant/tests`. Unit tests need nothing. `test_db.py` needs `make demo`.
