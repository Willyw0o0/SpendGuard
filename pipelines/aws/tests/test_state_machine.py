"""Static checks on the Step Functions definition (no AWS account needed)."""

import json
import re
from pathlib import Path

import pytest

ASL = Path(__file__).resolve().parents[1] / "step_functions" / "ingest.asl.json"


@pytest.fixture(scope="module")
def definition():
    return json.loads(ASL.read_text())


def all_states(states: dict):
    """Yield (name, state) for every state, including those inside Map processors."""
    for name, state in states.items():
        yield name, state, states
        if state["Type"] == "Map":
            yield from all_states(state["ItemProcessor"]["States"])


def test_start_state_exists(definition):
    assert definition["StartAt"] in definition["States"]


def test_every_next_points_to_a_real_state(definition):
    for name, state, scope in all_states(definition["States"]):
        targets = [state.get("Next")] + [c["Next"] for c in state.get("Catch", [])]
        for target in filter(None, targets):
            assert target in scope, f"{name} -> {target} does not exist"


def test_every_path_ends(definition):
    for name, state, _ in all_states(definition["States"]):
        assert state.get("Next") or state.get("End") or state["Type"] in ("Succeed", "Fail"), name


def test_every_task_retries(definition):
    for name, state, _ in all_states(definition["States"]):
        if state["Type"] == "Task" and name != "NotifyFailure":
            assert state.get("Retry"), f"{name} has no Retry"


def test_failures_are_reported(definition):
    states = definition["States"]
    for name in ("ExtractTables", "DedupeWithGlue"):
        assert states[name]["Catch"][0]["Next"] == "NotifyFailure"
    assert states["NotifyFailure"]["Next"] == "Failed"


def test_extracts_run_in_parallel(definition):
    assert definition["States"]["ExtractTables"]["MaxConcurrency"] == 5


def test_placeholders_are_the_terraform_variables(definition):
    found = set(re.findall(r"\$\{(\w+)\}", ASL.read_text()))
    assert found == {"extract_function_arn", "glue_job_name", "bucket", "alert_topic_arn"}


def test_no_other_template_syntax(definition):
    """templatefile treats every ${ and %{ as template code, even in a Comment.
    A stray "${...}" once broke the Terraform plan, so only the four names may appear."""
    text = ASL.read_text()
    assert text.count("${") == len(re.findall(r"\$\{(\w+)\}", text))
    assert "%{" not in text
