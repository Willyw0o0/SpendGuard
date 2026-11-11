"""The assistant HTTP API: auth, input checks, and the answer shape."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from spendguard_assistant.agent import Answer
from spendguard_assistant.server import create_app

SECRET = "test-secret-at-least-32-characters-long"


def token(role="analyst", secret=SECRET, minutes=5):
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": "ana", "role": role, "iat": now, "exp": now + timedelta(minutes=minutes)},
        secret,
        algorithm="HS256",
    )


class FakeAssistant:
    model = None

    def __init__(self):
        self.asked = []

    def ask(self, question):
        self.asked.append(question)
        return Answer(
            question, text="42", sql="SELECT 42", columns=["n"], rows=[[i] for i in range(80)]
        )


@pytest.fixture
def client():
    app = create_app(assistant=FakeAssistant(), jwt_secret=SECRET, mode="recorded")
    return app.test_client()


def auth(role="analyst", **kw):
    return {"Authorization": f"Bearer {token(role, **kw)}"}


def test_health_needs_no_token(client):
    assert client.get("/health").get_json() == {"status": "ok", "mode": "recorded"}


def test_ask_requires_a_valid_token(client):
    assert client.post("/ask", json={"question": "q"}).status_code == 401
    assert (
        client.post("/ask", json={"question": "q"}, headers=auth(secret="x" * 40)).status_code
        == 401
    )
    assert client.post("/ask", json={"question": "q"}, headers=auth(minutes=-1)).status_code == 401
    assert (
        client.post("/ask", json={"question": "q"}, headers=auth(role="guest")).status_code == 403
    )


def test_ask_validates_input(client):
    assert client.post("/ask", json={}, headers=auth()).status_code == 400
    assert client.post("/ask", json={"question": "  "}, headers=auth()).status_code == 400
    assert client.post("/ask", json={"question": "x" * 501}, headers=auth()).status_code == 400


def test_ask_returns_answer_with_row_preview(client):
    resp = client.post("/ask", json={"question": " How many? "}, headers=auth("admin"))
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["text"] == "42" and body["sql"] == "SELECT 42" and body["mode"] == "recorded"
    assert len(body["rows"]) == 50  # preview only


def test_questions_lists_nothing_for_a_non_replay_model(client):
    assert client.get("/questions", headers=auth()).get_json() == {
        "mode": "recorded",
        "questions": [],
    }


def test_metrics(client):
    client.post("/ask", json={"question": "q"}, headers=auth())
    assert b"spendguard_assistant_duration_seconds" in client.get("/metrics").data
