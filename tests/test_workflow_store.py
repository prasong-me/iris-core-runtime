from __future__ import annotations

import pytest

from iris_core_runtime.workflow_store import WorkflowError, WorkflowStore, DECLARED_ARCHITECTURE


@pytest.fixture
def store(tmp_path):
    value = WorkflowStore(f"sqlite:///{tmp_path / 'workflow.db'}", "test-user", allow_sqlite=True)
    value.initialize()
    return value


def test_history_does_not_invent_eight_steps(store):
    definition = store.read()
    assert definition["status"] == "blocked_missing_source"
    assert definition["version"] == 0
    assert definition["architecture"]["workflow_eight_steps"]["status"] == "DECLARED_NOT_VERIFIED"
    assert definition["architecture"]["general_user_workflow_eight_steps"]["status"] == "UNKNOWN_BLOCKED"
    assert definition["architecture"]["general_user_workflow_eight_steps"]["steps"] == []
    with pytest.raises(WorkflowError, match="EIGHT_SOURCE_BACKED"):
        store.upsert(workflow_id="IRIS-USER-WORKFLOW", title="IRIS", steps=[],
                     source="history-search", source_evidence="No exact 8-step definition found",
                     user_confirmed=True)


def valid_steps():
    return [
        {"name": f"User-defined step {n}", "goal": f"goal {n}", "scope": f"scope {n}",
         "prerequisites": ["previous step complete"] if n > 1 else ["user task exists"],
         "expected_output": f"output {n}", "decision_gate": f"gate {n}",
         "next_step": n + 1 if n < 8 else "complete"}
        for n in range(1, 9)
    ]


def test_versioned_workflow_sequential_execution_and_reopen(store, tmp_path):
    created = store.upsert(workflow_id="user-workflow", title="User workflow", steps=valid_steps(),
                           source="explicit-user-instruction", source_evidence="Eight ordered steps supplied by user",
                           user_confirmed=True)
    assert created["version"] == 1
    activated = store.activate("user-workflow", 1, source="user", explicit_confirmation=True)
    assert activated["status"] == "active"
    run = store.start("user-workflow")
    with pytest.raises(WorkflowError, match="OUT_OF_ORDER"):
        store.advance(run["run_id"], 2, {"output": "two", "evidence": ["source://step-2"], "gate_passed": True}, source="runtime", prerequisites_met=True)
    with pytest.raises(WorkflowError, match="PREREQUISITES"):
        store.advance(run["run_id"], 1, {"done": True}, source="runtime", prerequisites_met=False)
    result = store.advance(run["run_id"], 1, {"output": "one", "evidence": ["source://step-1"], "gate_passed": True}, source="runtime",
                           prerequisites_met=True)
    assert result["next_step"] == 2
    reopened = WorkflowStore(f"sqlite:///{tmp_path / 'workflow.db'}", "test-user", allow_sqlite=True)
    reopened.initialize()
    events = reopened.run_events(run["run_id"])
    assert [event["event_type"] for event in events] == ["run_started", "step_completed"]
    assert events[-1]["step_no"] == 1


def test_activation_requires_confirmation_and_order(store):
    created = store.upsert(workflow_id="user-workflow", title="User workflow", steps=valid_steps(),
                           source="user", source_evidence="user-supplied steps", user_confirmed=True)
    with pytest.raises(WorkflowError, match="ACTIVATION_CONFIRMATION"):
        store.activate("user-workflow", created["version"], source="runtime", explicit_confirmation=False)


def test_workflow_owner_isolation(tmp_path):
    path = f"sqlite:///{tmp_path / 'shared.db'}"
    a = WorkflowStore(path, "a", allow_sqlite=True)
    b = WorkflowStore(path, "b", allow_sqlite=True)
    a.initialize()
    b.initialize()
    created = a.upsert(workflow_id="private", title="Private", steps=valid_steps(),
                       source="user", source_evidence="user-authored", user_confirmed=True)
    assert b.read("private")["status"] == "NOT_FOUND"
    assert created["version"] == 1


def test_skip_requires_reason(store):
    created = store.upsert(workflow_id="user-workflow", title="User workflow", steps=valid_steps(),
                           source="user", source_evidence="user-authored", user_confirmed=True)
    store.activate("user-workflow", created["version"], source="user", explicit_confirmation=True)
    run = store.start("user-workflow")
    with pytest.raises(WorkflowError, match="SKIP_REQUIRES"):
        store.advance(run["run_id"], 1, {}, source="user", prerequisites_met=True,
                      explicit_skip=True, skip_reason=" ")


def test_step_requires_output_evidence_and_gate(store):
    created = store.upsert(workflow_id="user-workflow", title="User workflow", steps=valid_steps(),
                           source="user", source_evidence="user-authored", user_confirmed=True)
    store.activate("user-workflow", created["version"], source="user", explicit_confirmation=True)
    run = store.start("user-workflow")
    with pytest.raises(WorkflowError, match="OUTPUT_EVIDENCE_AND_GATE"):
        store.advance(run["run_id"], 1, {"output": "present"}, source="runtime", prerequisites_met=True)


def test_recovered_flow2_has_eight_source_mapped_steps_and_stays_inactive(store):
    flow = store.read("IRIS-FLOW-2-GLOBAL-CONTROLLER")
    assert flow["status"] == "declared_unverified"
    assert len(flow["steps"]) == 8
    assert [step["adapter_id"] for step in flow["steps"]] == [
        "ADAPTER_02", "ADAPTER_03", "ADAPTER_04", "ADAPTER_05",
        "ADAPTER_06", "ADAPTER_07", "ADAPTER_08", "ADAPTER_09",
    ]
    assert flow["steps"][0]["sequence"] == "1.1"
    assert flow["steps"][-1]["expected_output"] == "Global cross-level project state synchronized in SMPE_IRIS_SYS_DB_01."
    with pytest.raises(WorkflowError, match="NOT_ACTIVE"):
        store.start("IRIS-FLOW-2-GLOBAL-CONTROLLER")


def test_postgres_workflow_and_run_events_survive_store_recreation():
    import os
    import uuid
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")
    user_id = "workflow-ci-" + str(uuid.uuid4())
    first = WorkflowStore(database_url, user_id)
    first.initialize()
    created = first.upsert(workflow_id="restart-test", title="PostgreSQL restart",
                           steps=valid_steps(), source="automated-test",
                           source_evidence="PostgreSQL persistence integration test",
                           user_confirmed=True)
    first.activate("restart-test", created["version"], source="automated-test",
                   explicit_confirmation=True)
    run = first.start("restart-test")
    first.advance(run["run_id"], 1,
                  {"output": "persisted", "evidence": ["ci:workflow-step-1"], "gate_passed": True},
                  source="automated-test", prerequisites_met=True)
    restarted = WorkflowStore(database_url, user_id)
    restarted.initialize()
    assert restarted.read("restart-test")["status"] == "active"
    events = restarted.run_events(run["run_id"])
    assert [event["event_type"] for event in events] == ["run_started", "step_completed"]
    assert events[-1]["step_no"] == 1


def test_explicit_skip_is_reasoned_and_audited(store):
    created = store.upsert(workflow_id="user-workflow", title="User workflow", steps=valid_steps(),
                           source="user", source_evidence="user-authored", user_confirmed=True)
    store.activate("user-workflow", created["version"], source="user", explicit_confirmation=True)
    run = store.start("user-workflow")
    result = store.advance(run["run_id"], 1, {"reason": "not applicable"}, source="explicit-user-override",
                           prerequisites_met=True, explicit_skip=True,
                           skip_reason="User explicitly authorized this step to be skipped.")
    assert result["next_step"] == 2
    events = store.run_events(run["run_id"])
    assert events[-1]["event_type"] == "step_skipped"
    assert "explicitly authorized" in events[-1]["details"]
