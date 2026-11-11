"""LiveModel sends the right request, and RecordingModel saves replayable files.
A fake client stands in for the Anthropic SDK, so no key or network is needed."""

import json
from types import SimpleNamespace

from spendguard_assistant.config import Settings
from spendguard_assistant.llm import LiveModel, RecordingModel, ReplayModel, make_model
from spendguard_assistant.prompts import SYSTEM_PROMPT
from spendguard_assistant.tools import TOOLS


class FakeResponse:
    stop_reason = "end_turn"
    content = [SimpleNamespace(type="text", text="hi")]

    def to_dict(self):
        return {
            "content": [{"type": "text", "text": "hi"}],
            "usage": {"input_tokens": 7, "output_tokens": 3, "cache_read_input_tokens": None},
        }


class FakeMessages:
    def __init__(self):
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return FakeResponse()


def fake_client():
    return SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages()))


def test_live_request_shape():
    client = fake_client()
    settings = Settings(mode="live", model="claude-opus-5-5", effort="low")
    reply = LiveModel(settings, client=client).create([{"role": "user", "content": "q"}])
    kw = client.beta.messages.kwargs
    assert kw["model"] == "claude-opus-5-5"
    assert kw["system"] == SYSTEM_PROMPT
    assert kw["tools"] == TOOLS and all(t["strict"] for t in kw["tools"])
    assert kw["output_config"] == {"effort": "low"}
    assert kw["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in kw["betas"]
    assert kw["cache_control"] == {"type": "ephemeral"}
    assert "thinking" not in kw and "temperature" not in kw
    assert reply.blocks == [{"type": "text", "text": "hi"}]
    assert reply.usage == {
        "input_tokens": 7,
        "output_tokens": 3,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    # The SDK's own objects go back into the conversation, unchanged.
    assert reply.content == FakeResponse.content


def test_recording_can_be_replayed(tmp_path):
    settings = Settings(mode="live")
    model = RecordingModel(LiveModel(settings, client=fake_client()), tmp_path)
    model.create([{"role": "user", "content": "How many?"}])
    path = model.save("q01", "How many?")
    rec = json.loads(path.read_text())
    assert rec["source"] == "recorded" and rec["model"] == settings.model
    replay = ReplayModel(tmp_path)
    assert replay.create([{"role": "user", "content": "How many?"}]).blocks == [
        {"type": "text", "text": "hi"}
    ]


def test_make_model_modes(tmp_path):
    assert isinstance(make_model(Settings(mode="recorded", recordings_dir=tmp_path)), ReplayModel)
    try:
        make_model(Settings(mode="banana"))
    except ValueError as exc:
        assert "recorded or live" in str(exc)


def test_api_errors_become_a_clear_message():
    import anthropic
    from spendguard_assistant.agent import Assistant
    from spendguard_assistant.llm import ModelUnavailable

    class Failing(FakeMessages):
        def create(self, **kwargs):
            raise anthropic.APIConnectionError(request=None)

    client = fake_client()
    client.beta.messages = Failing()
    model = LiveModel(Settings(mode="live"), client=client)
    try:
        model.create([{"role": "user", "content": "q"}])
    except ModelUnavailable as exc:
        assert "Could not reach" in str(exc)
    answer = Assistant(model, None).ask("q")
    assert answer.outcome == "model_unavailable"
