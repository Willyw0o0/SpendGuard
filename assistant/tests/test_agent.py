"""The agent loop, with a fake model and a fake warehouse. No database or API."""

import json

from spendguard_assistant.agent import Assistant
from spendguard_assistant.llm import NoRecording, ReplayModel, Reply, normalize

from .conftest import FakeModel, FakeWarehouse, text, tool_use


def test_runs_tools_and_returns_the_last_good_query(warehouse):
    model = FakeModel(
        [
            Reply("tool_use", [text("Let me look."), tool_use(1, "list_tables"), tool_use(2, "describe_table", table="marts.dim_users")]),
            Reply("tool_use", [tool_use(3, "run_query", sql="SELECT count(*) FROM marts.dim_users")]),
            Reply("end_turn", [text("There are 42 cardholders.")], {"input_tokens": 10, "output_tokens": 5}),
        ]
    )  # fmt: skip
    answer = Assistant(model, warehouse).ask("How many cardholders?")
    assert answer.outcome == "answered"
    assert answer.text == "There are 42 cardholders."
    assert answer.sql == "SELECT count(*) FROM marts.dim_users"
    assert answer.rows == [[42]]
    assert [s.tool for s in answer.steps] == ["list_tables", "describe_table", "run_query"]
    assert answer.model_calls == 3
    assert answer.usage["input_tokens"] == 10


def test_parallel_tool_results_go_back_in_one_message(warehouse):
    model = FakeModel(
        [
            Reply(
                "tool_use",
                [
                    tool_use(1, "list_tables"),
                    tool_use(2, "describe_table", table="marts.dim_users"),
                ],
            ),
            Reply("end_turn", [text("done")]),
        ]
    )
    Assistant(model, warehouse).ask("q")
    last = model.requests[1][-1]
    assert last["role"] == "user"
    assert [b["tool_use_id"] for b in last["content"]] == ["toolu_1", "toolu_2"]
    assert all(b["type"] == "tool_result" for b in last["content"])


def test_errors_go_back_to_the_model_marked_is_error():
    wh = FakeWarehouse(fail_sql={"SELECT nope FROM marts.dim_users"})
    model = FakeModel(
        [
            Reply("tool_use", [tool_use(1, "run_query", sql="SELECT nope FROM marts.dim_users")]),
            Reply("tool_use", [tool_use(2, "run_query", sql="DELETE FROM marts.dim_users")]),
            Reply(
                "tool_use", [tool_use(3, "run_query", sql="SELECT count(*) FROM marts.dim_users")]
            ),
            Reply("end_turn", [text("42")]),
        ]
    )
    answer = Assistant(model, wh).ask("q")
    results = [
        m["content"][0]
        for m in model.requests[3]
        if m["role"] == "user" and isinstance(m["content"], list)
    ]
    assert [r["is_error"] for r in results] == [True, True, False]
    assert "Database error" in json.loads(results[0]["content"])["error"]
    assert "Query rejected" in json.loads(results[1]["content"])["error"]
    assert wh.queries == [
        "SELECT nope FROM marts.dim_users",
        "SELECT count(*) FROM marts.dim_users",
    ]  # DELETE never ran
    assert answer.sql == "SELECT count(*) FROM marts.dim_users"


def test_text_without_a_query_is_no_answer(warehouse):
    answer = Assistant(
        FakeModel([Reply("end_turn", [text("I can't delete data.")])]), warehouse
    ).ask("delete it")
    assert answer.outcome == "no_answer"
    assert answer.text == "I can't delete data."


def test_stops_after_max_turns(warehouse):
    loop = [Reply("tool_use", [tool_use(i, "list_tables")]) for i in range(5)]
    answer = Assistant(FakeModel(loop), warehouse, max_turns=3).ask("q")
    assert answer.outcome == "no_answer"
    assert answer.model_calls == 3
    assert "Stopped after 3" in answer.text


def test_refusal(warehouse):
    answer = Assistant(FakeModel([Reply("refusal", [])]), warehouse).ask("q")
    assert answer.outcome == "refused"


def test_unknown_tool_is_an_error_result(warehouse):
    model = FakeModel(
        [Reply("tool_use", [tool_use(1, "drop_everything")]), Reply("end_turn", [text("ok")])]
    )
    answer = Assistant(model, warehouse).ask("q")
    assert answer.steps[0].is_error


def test_replay_returns_responses_by_turn(tmp_path, warehouse):
    rec = {
        "question": "How many cardholders?",
        "source": "scripted",
        "responses": [
            {"stop_reason": "tool_use", "content": [tool_use(1, "run_query", sql="SELECT 1")]},
            {"stop_reason": "end_turn", "content": [text("42")]},
        ],
    }
    (tmp_path / "q.json").write_text(json.dumps(rec))
    model = ReplayModel(tmp_path)
    assert model.has("how many  cardholders")  # case, spaces, and ? do not matter
    answer = Assistant(model, warehouse).ask("How many cardholders?")
    assert answer.text == "42" and answer.rows == [[42]]
    missing = Assistant(model, warehouse).ask("Something else")
    assert missing.outcome == "no_recording"


def test_replay_that_runs_out_raises(tmp_path):
    (tmp_path / "q.json").write_text(
        json.dumps({"question": "q", "source": "scripted", "responses": []})
    )
    model = ReplayModel(tmp_path)
    try:
        model.create([{"role": "user", "content": "q"}])
    except NoRecording as exc:
        assert "ran out" in str(exc)
    else:
        raise AssertionError("expected NoRecording")


def test_normalize():
    assert normalize("  What IS the\nrate? ") == "what is the rate"
