# 023: The LLM assistant as a small tool use loop with recorded mode

**Status:** Accepted, 2026-12-01

## Problem

Business users want answers without writing SQL. The assistant must turn a question into read only SQL on the warehouse, run it, and answer in plain English. The build has no Anthropic API key, yet tests and CI must run the real assistant code.

## Options

1. **One prompt that returns SQL**, then run it. Simple, but the model guesses column names and cannot recover from an error.
2. **A tool use loop on the Messages API.** The model calls `list_tables`, `describe_table`, and `run_query`, reads errors, and fixes its SQL. We own the loop (about 60 lines in `agent.py`).
3. **Anthropic Managed Agents.** Anthropic hosts the loop. Less code, but the tools would have to reach a database on a laptop, and tests could not replay a run without the API.
4. **An agent framework** (LangChain and similar). More abstraction than three tools need, and harder to explain line by line.

## Decision

Option 2. `assistant/spendguard_assistant/agent.py` sends the question and three strict tool schemas, runs whatever tools come back (all results in one message, errors marked `is_error`), and stops at a text answer or after 8 model calls. The answer keeps the last query that ran without error, its rows, and every step.

Where responses come from is one swappable object (`llm.py`):

- `LiveModel`: `claude-opus-5-5` by default (`ASSISTANT_MODEL`), effort `medium`, adaptive thinking, prompt caching on the growing conversation, and server side fallback if a safety classifier declines.
- `ReplayModel` (recorded mode, the default): returns saved responses in order. The tools still run against the real warehouse, so recorded mode tests everything except the model.
- `RecordingModel`: a live run that saves each conversation for replay (`--record`).

The service (`server.py`, port 8200) accepts the main API's JWTs, so the portal chat (Phase 8) needs no second login.

## Tradeoffs

- We maintain the loop. It is short, and owning it is what makes replay possible.
- The shipped recordings are scripted, not recorded, because there was no key. The eval report says this at the top and AI_USAGE.md explains it. One live run with `--record` replaces them.
- Replay matches by question text. A new question needs live mode.
- Opus is the default for quality. `ASSISTANT_MODEL` can name a cheaper model after the eval shows it holds up.
