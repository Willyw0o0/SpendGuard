"""The agent loop: question in, answer with the SQL and rows out.

1. Send the question and the three tool definitions to the model.
2. If the model asks for tools, run them (tools.py) and send the results back.
3. Repeat until the model answers in text, or max_turns model calls pass.

The answer keeps the last query that ran without error. The eval grades that
query's rows against a known correct query, so wording does not matter.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field

from prometheus_client import Counter

from .db import Warehouse
from .llm import ModelUnavailable, NoRecording
from .tools import as_text, run_tool

log = logging.getLogger("assistant")

QUESTIONS = Counter(
    "spendguard_assistant_questions_total",
    "Questions answered, by outcome (answered, no_answer, refused, no_recording, model_unavailable, error).",
    ["outcome"],
)
TOOL_CALLS = Counter(
    "spendguard_assistant_tool_calls_total",
    "Tool calls the model made, by tool and outcome (ok or error).",
    ["tool", "outcome"],
)
TOKENS = Counter(
    "spendguard_assistant_tokens_total",
    "Model tokens used in live mode, by kind (input, output, cache_read, cache_write).",
    ["kind"],
)

TOKEN_KINDS = {
    "input_tokens": "input",
    "output_tokens": "output",
    "cache_read_input_tokens": "cache_read",
    "cache_creation_input_tokens": "cache_write",
}


@dataclass
class Step:
    tool: str
    input: dict
    is_error: bool
    summary: str  # short description for logs and reports


@dataclass
class Answer:
    question: str
    text: str = ""
    sql: str | None = None  # last query that ran without error
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    truncated: bool = False
    steps: list[Step] = field(default_factory=list)
    model_calls: int = 0
    usage: dict = field(default_factory=dict)
    outcome: str = "answered"
    seconds: float = 0.0

    def as_dict(self) -> dict:
        return asdict(self)


def summarize(name: str, result: dict, is_error: bool) -> str:
    if is_error:
        return result.get("error", "error")
    if name == "list_tables":
        return f"{len(result['tables'])} tables"
    if name == "describe_table":
        return f"{result['table']}: {len(result['columns'])} columns"
    return f"{result['row_count']} rows in {result['ms']} ms" + (
        " (truncated)" if result["truncated"] else ""
    )


class Assistant:
    def __init__(self, model, warehouse: Warehouse, max_turns: int = 8):
        self.model = model
        self.warehouse = warehouse
        self.max_turns = max_turns

    def ask(self, question: str) -> Answer:
        started = time.perf_counter()
        answer = Answer(question=question)
        try:
            self._loop(question, answer)
        except NoRecording as exc:
            answer.outcome, answer.text = "no_recording", str(exc)
        except ModelUnavailable as exc:
            log.warning("model unavailable: %s", exc)
            answer.outcome, answer.text = "model_unavailable", str(exc)
        except Exception:
            log.exception("assistant failed")
            answer.outcome, answer.text = (
                "error",
                "Something went wrong while answering. Try again.",
            )
        answer.seconds = round(time.perf_counter() - started, 2)
        QUESTIONS.labels(answer.outcome).inc()
        log.info(
            "answered",
            extra={"outcome": answer.outcome, "model_calls": answer.model_calls,
                   "tool_calls": len(answer.steps), "seconds": answer.seconds},
        )  # fmt: skip
        return answer

    def _loop(self, question: str, answer: Answer) -> None:
        messages: list[dict] = [{"role": "user", "content": question}]
        for _ in range(self.max_turns):
            reply = self.model.create(messages)
            answer.model_calls += 1
            for key, kind in TOKEN_KINDS.items():
                n = reply.usage.get(key) or 0
                answer.usage[key] = answer.usage.get(key, 0) + n
                if getattr(self.model, "source", "") == "live":
                    TOKENS.labels(kind).inc(n)
            messages.append({"role": "assistant", "content": reply.content})

            text = "\n".join(b["text"] for b in reply.blocks if b.get("type") == "text").strip()
            if reply.stop_reason == "refusal":
                answer.outcome, answer.text = (
                    "refused",
                    "The model declined to answer this question.",
                )
                return
            tool_uses = [b for b in reply.blocks if b.get("type") == "tool_use"]
            if reply.stop_reason != "tool_use" or not tool_uses:
                answer.text = text
                if reply.stop_reason == "max_tokens":
                    answer.text += "\n\n(The answer was cut off.)"
                if answer.sql is None:
                    answer.outcome = "no_answer"  # a text reply with no successful query
                return

            # Run every tool the model asked for, and send all results back in one message.
            results = []
            for block in tool_uses:
                result, is_error = run_tool(self.warehouse, block["name"], block["input"])
                TOOL_CALLS.labels(block["name"], "error" if is_error else "ok").inc()
                answer.steps.append(
                    Step(
                        block["name"],
                        block["input"],
                        is_error,
                        summarize(block["name"], result, is_error),
                    )
                )
                if block["name"] == "run_query" and not is_error:
                    answer.sql = block["input"]["sql"]
                    answer.columns, answer.rows = result["columns"], result["rows"]
                    answer.truncated = result["truncated"]
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block["id"],
                        "content": as_text(result),
                        "is_error": is_error,
                    }
                )
            messages.append({"role": "user", "content": results})

        answer.outcome = "no_answer"
        answer.text = f"Stopped after {self.max_turns} model calls without a final answer."
