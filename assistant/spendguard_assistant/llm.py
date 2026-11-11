"""Where model responses come from: the live Anthropic API, or saved recordings.

The agent loop (agent.py) does not care which one it talks to. Both return a
Reply with the same fields, so tests and CI run the real loop, the real tools,
and the real database without an API key or network access.

Recording files (assistant/recordings/<name>.json) hold one question and the
model's responses in order. "source" says where they came from:
  recorded  saved from a live run (`--record`), with the model id
  scripted  written by hand in the same format, because the build had no API
            key. These test the loop, tools, guards, and grading, not the model.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .config import Settings
from .prompts import SYSTEM_PROMPT
from .tools import TOOLS

USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


@dataclass
class Reply:
    stop_reason: str
    blocks: list[dict]  # content blocks as plain dicts (text, tool_use, thinking, ...)
    usage: dict = field(default_factory=dict)
    # What goes back into the conversation. For live replies this is the SDK's
    # own content objects, so thinking and fallback blocks are returned unchanged.
    history_content: list | None = None

    @property
    def content(self) -> list:
        return self.history_content if self.history_content is not None else self.blocks


def normalize(question: str) -> str:
    """Recordings are found by question text, ignoring case, spaces, and end punctuation."""
    return re.sub(r"\s+", " ", question.strip().lower()).rstrip("?.! ")


class NoRecording(LookupError):
    pass


class ModelUnavailable(RuntimeError):
    """The live API could not answer: no key, rate limited, or down."""


class LiveModel:
    """Calls the Anthropic Messages API. Needs ANTHROPIC_API_KEY."""

    source = "live"

    def __init__(self, settings: Settings, client=None):
        import anthropic

        self.settings = settings
        self.client = client or anthropic.Anthropic(max_retries=3, timeout=120.0)

    def create(self, messages: list[dict]) -> Reply:
        import anthropic

        try:
            resp = self._call(messages)
        # Most specific first. The SDK already retried 429s and 5xx errors 3 times.
        except anthropic.AuthenticationError as exc:
            raise ModelUnavailable("The API key was rejected. Check ANTHROPIC_API_KEY.") from exc
        except anthropic.RateLimitError as exc:
            raise ModelUnavailable("The API is rate limiting us. Try again in a minute.") from exc
        except anthropic.APIStatusError as exc:
            raise ModelUnavailable(f"The API returned an error ({exc.status_code}).") from exc
        except anthropic.APIConnectionError as exc:
            raise ModelUnavailable("Could not reach the Anthropic API.") from exc
        except TypeError as exc:
            # The SDK raises TypeError before any request when it finds no credentials.
            if "authentication" not in str(exc):
                raise
            raise ModelUnavailable(
                "Live mode needs ANTHROPIC_API_KEY. Set it in .env, or use ASSISTANT_MODE=recorded."
            ) from exc
        raw = resp.to_dict()
        usage = {k: raw.get("usage", {}).get(k) or 0 for k in USAGE_KEYS}
        return Reply(resp.stop_reason, raw["content"], usage, history_content=list(resp.content))

    def _call(self, messages: list[dict]):
        return self.client.beta.messages.create(
            model=self.settings.model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
            # Thinking is adaptive on current models. Effort sets how hard it thinks.
            output_config={"effort": self.settings.effort},
            # Cache the growing conversation, so each loop turn rereads it cheaply.
            cache_control={"type": "ephemeral"},
            # If a safety classifier declines, the API retries on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )


class ReplayModel:
    """Returns saved responses in order, one per model call."""

    source = "recorded"

    def __init__(self, recordings_dir: Path):
        self.recordings: dict[str, dict] = {}
        for path in sorted(Path(recordings_dir).glob("*.json")):
            rec = json.loads(path.read_text())
            self.recordings[normalize(rec["question"])] = rec

    def has(self, question: str) -> bool:
        return normalize(question) in self.recordings

    def recording_for(self, question: str) -> dict:
        try:
            return self.recordings[normalize(question)]
        except KeyError:
            raise NoRecording(
                "No recording for this question. Recorded mode can only replay saved questions. "
                "Set ASSISTANT_MODE=live and ANTHROPIC_API_KEY to ask anything."
            ) from None

    def create(self, messages: list[dict]) -> Reply:
        rec = self.recording_for(messages[0]["content"])
        turn = sum(m["role"] == "assistant" for m in messages)
        if turn >= len(rec["responses"]):
            raise NoRecording("The recording ran out of responses before the model finished.")
        r = rec["responses"][turn]
        return Reply(r["stop_reason"], r["content"], r.get("usage", {}))


class RecordingModel:
    """Wraps LiveModel and saves every response, so the run can be replayed later."""

    source = "live"

    def __init__(self, live: LiveModel, recordings_dir: Path):
        self.live = live
        self.dir = Path(recordings_dir)
        self.responses: list[dict] = []

    def create(self, messages: list[dict]) -> Reply:
        if len(messages) == 1:
            self.responses = []  # a new question
        reply = self.live.create(messages)
        self.responses.append(
            {"stop_reason": reply.stop_reason, "content": reply.blocks, "usage": reply.usage}
        )
        return reply

    def save(self, name: str, question: str) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{name}.json"
        rec = {
            "question": question,
            "source": "recorded",
            "model": self.live.settings.model,
            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "responses": self.responses,
        }
        path.write_text(json.dumps(rec, indent=2) + "\n")
        return path


def make_model(settings: Settings, record: bool = False):
    if settings.mode == "live":
        live = LiveModel(settings)
        return RecordingModel(live, settings.recordings_dir) if record else live
    if settings.mode == "recorded":
        return ReplayModel(settings.recordings_dir)
    raise ValueError(f"ASSISTANT_MODE must be recorded or live, not {settings.mode!r}")
