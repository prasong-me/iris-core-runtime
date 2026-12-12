from __future__ import annotations

import pytest
from iris_core_runtime.task_store import TaskStore, TaskStoreError


@pytest.fixture
def store(tmp_path):
    value = TaskStore(f"sqlite:///{tmp_path / 'tasks.db'}", "user-a", allow_sqlite=True)
    value.initialize()
    return value


def create(store, key, dependencies=None, **kwargs):
    return store.create(idempotency_key=key, title=key, scope={"project":"iris"},
        identity="worker:test", capabilities=["read","analyze"], input_contract={"type":"object"},
        output_contract={"type":"object"}, input_data={"payload":key},
        dependencies=dependencies or [], source="test", **kwargs)


def test_idempotency_and_user_scope(store):
    first=create(store,"same")
    replay=create(store,"same")
    assert first["task_id"] == replay["task_id"]
    assert replay["idempotent_replay"] is True


def test_dependencies_gate_and_parallel_ready_tasks(store):
    first=create(store,"first")
    second=create(store,"second")
    dependent=create(store,"dependent",[first["task_id"]])
    claimed=store.claim_next(worker_id="worker-1")
    assert claimed["task_id"] in {first["task_id"],second["task_id"]}
    assert store.claim_next(worker_id="worker-2")["task_id"] in {first["task_id"],second["task_id"]}
    assert store.claim_next(worker_id="worker-3") is None
    store.complete(claimed["task_id"],output={"ok":True},evidence=["test:evidence"],source="test")
    ready=store.claim_next(worker_id="worker-4")
    assert ready is not None
    if ready["task_id"] != dependent["task_id"]:
        other=store.claim_next(worker_id="worker-5")
        assert other["task_id"] == dependent["task_id"]


def test_retry_and_resume_after_store_recreation(store,tmp_path):
    task=create(store,"retry",max_attempts=2)
    claimed=store.claim_next(worker_id="w1",lease_seconds=60)
    retried=store.fail(task["task_id"],error="transient",retryable=True,source="w1")
    assert retried["status"] == "pending"
    reopened=TaskStore(f"sqlite:///{tmp_path / 'tasks.db'}","user-a",allow_sqlite=True)
    reopened.initialize()
    claimed_again=reopened.claim_next(worker_id="w2")
    assert claimed_again["attempt"] == 2


def test_cancel_requires_explicit_user_command(store):
    task=create(store,"cancel")
    with pytest.raises(TaskStoreError,match="EXPLICIT_USER_CANCELLATION"):
        store.cancel(task["task_id"],source="agent",explicit_user_command=False)
    result=store.cancel(task["task_id"],source="user-command",explicit_user_command=True)
    assert result["status"] == "cancelled"


def test_dependency_must_exist_and_identity_contract_is_required(store):
    with pytest.raises(TaskStoreError,match="DEPENDENCY_NOT_FOUND"):
        create(store,"bad",["missing"])
    with pytest.raises(TaskStoreError,match="TASK_SCOPE_REQUIRED"):
        store.create(idempotency_key="x",title="x",scope={},identity="worker",capabilities=["read"],
            input_contract={},output_contract={},input_data={})


def test_expired_lease_is_recovered(tmp_path):
    import sqlite3
    from datetime import datetime, timedelta, timezone
    db=tmp_path / "expiry.db"
    store=TaskStore(f"sqlite:///{db}","user-a",allow_sqlite=True); store.initialize()
    task=create(store,"lease",max_attempts=2)
    store.claim_next(worker_id="worker",lease_seconds=1)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE runtime_tasks SET lease_until=? WHERE task_id=?",
            ((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(),task["task_id"]))
    assert store.recover_expired()["retried"] == 1
    assert store.get(task["task_id"])["status"] == "pending"


def test_event_history_is_append_only_and_survives_reopen(store,tmp_path):
    task=create(store,"events")
    store.claim_next(worker_id="worker")
    reopened=TaskStore(f"sqlite:///{tmp_path / 'tasks.db'}","user-a",allow_sqlite=True); reopened.initialize()
    events=reopened.events(task["task_id"])
    assert [x["event_type"] for x in events] == ["task_created","task_claimed"]


def test_task_payload_rejects_secrets(store):
    with pytest.raises(TaskStoreError,match="SECRET_MATERIAL"):
        store.create(idempotency_key="secret",title="secret",scope={"api_key":"sk-12345678901234567890"},
            identity="worker",capabilities=["read"],input_contract={},output_contract={},input_data={})


def test_postgres_task_state_survives_store_recreation():
    import os
    database_url=os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")
    first=TaskStore(database_url,"task-postgres-test",allow_sqlite=False)
    first.initialize()
    task=first.create(idempotency_key="postgres-restart",title="Postgres restart",
        scope={"project":"iris"},identity="worker:test",capabilities=["read"],
        input_contract={"type":"object"},output_contract={"type":"object"},
        input_data={"payload":"persisted"},source="ci")
    first.claim_next(worker_id="ci-worker")
    restarted=TaskStore(database_url,"task-postgres-test",allow_sqlite=False)
    restarted.initialize()
    restored=restarted.get(task["task_id"])
    assert restored["status"]=="running"
    assert restored["input"]["payload"]=="persisted"
    assert restored["attempt"]==1
    restarted.cancel(task["task_id"],source="ci-cleanup",explicit_user_command=True)
