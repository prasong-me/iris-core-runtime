from __future__ import annotations

import uuid
import pytest
from iris_core_runtime.context_store import ContextStore, ContextStoreError


@pytest.fixture
def store(tmp_path):
    value = ContextStore(f"sqlite:///{tmp_path / 'context.db'}", "test-user", allow_sqlite=True)
    value.initialize()
    return value


def sample(store):
    return store.upsert(category="preference", title="Language", content="Thai responses",
                        source="user-confirmed-chat", source_evidence="User explicitly asked for Thai responses.",
                        user_confirmed=True)


def test_read_write_search_delete_and_audit(store):
    item = sample(store)
    assert item["category"] == "preference"
    assert item["source"] == "user-confirmed-chat"
    assert item["updated_at"]
    assert store.read_context()["categories"]["preference"][0]["id"] == item["id"]
    assert store.search("Thai")[0]["id"] == item["id"]
    deleted = store.delete(item["id"], source="user-request", explicit_confirmation=True)
    assert deleted["deleted"] is True
    assert store.get(item["id"]) is None


def test_data_survives_store_recreation(store, tmp_path):
    item = sample(store)
    reopened = ContextStore(f"sqlite:///{tmp_path / 'context.db'}", "test-user", allow_sqlite=True)
    reopened.initialize()
    assert reopened.get(item["id"])["content"] == "Thai responses"


def test_invalid_category_and_unconfirmed_write(store):
    with pytest.raises(ContextStoreError): store.upsert(category="other",title="x",content="y",source="s",source_evidence="e",user_confirmed=True)
    with pytest.raises(ContextStoreError): store.upsert(category="preference",title="x",content="y",source="s",source_evidence="e",user_confirmed=False)


def test_secret_material_rejected(store):
    with pytest.raises(ContextStoreError, match="SENSITIVE"):
        store.upsert(category="stable_fact",title="API key",content="api_key=sk-12345678901234567890",
                     source="user",source_evidence="User pasted key",user_confirmed=True)


def test_invalid_search_limit_and_id(store):
    with pytest.raises(ContextStoreError): store.search("test",limit=1000)
    with pytest.raises(ContextStoreError): store.delete("bad-id",source="user",explicit_confirmation=True)


def test_user_isolation(tmp_path):
    db = f"sqlite:///{tmp_path / 'shared.db'}"
    a=ContextStore(db,"user-a",allow_sqlite=True); b=ContextStore(db,"user-b",allow_sqlite=True)
    a.initialize(); a_item=a.upsert(category="decision",title="A",content="private to A",source="chat",source_evidence="A said it",user_confirmed=True)
    assert b.read_context()["count"] == 0
    assert b.get(a_item["id"]) is None

def test_update_increments_version_and_refreshes_source(store):
    item = sample(store)
    updated = store.upsert(category="active_project", title="Project", content="IRIS context service",
                           source="new-user-confirmation", source_evidence="User confirmed the project is active.",
                           user_confirmed=True, item_id=item["id"])
    assert updated["id"] == item["id"]
    assert updated["version"] == 2
    assert updated["source"] == "new-user-confirmation"
    assert updated["updated_at"]


def test_invalid_item_id_and_untrusted_category_type(store):
    with pytest.raises(ContextStoreError, match="INVALID_ITEM_ID"):
        store.upsert(category="decision", title="x", content="y", source="s", source_evidence="e",
                     user_confirmed=True, item_id="not-a-uuid")
    with pytest.raises(ContextStoreError, match="INVALID_CATEGORY"):
        store.upsert(category=[], title="x", content="y", source="s", source_evidence="e", user_confirmed=True)

def test_postgres_data_survives_store_recreation():
    import os
    database_url = os.getenv("TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("TEST_POSTGRES_URL is not configured")
    user_id = "ci-" + str(uuid.uuid4())
    first = ContextStore(database_url, user_id)
    first.initialize()
    item = first.upsert(category="active_project", title="Restart persistence",
                        content="PostgreSQL record survives service process restart",
                        source="automated-test", source_evidence="CI integration test",
                        user_confirmed=True)
    restarted = ContextStore(database_url, user_id)
    restarted.initialize()
    restored = restarted.get(item["id"])
    assert restored["content"] == item["content"]
    assert restored["source"] == "automated-test"
    assert restored["updated_at"]
    restarted.delete(item["id"], source="automated-test-cleanup", explicit_confirmation=True)

def test_sensitive_context_requires_separate_explicit_confirmation(store):
    with pytest.raises(ContextStoreError, match="SENSITIVE_DATA_CONFIRMATION"):
        store.upsert(category="stable_fact", title="Sensitive record", content="User explicitly labels this sensitive",
                     source="user-request", source_evidence="User requested storage",
                     user_confirmed=True, sensitive_data=True)
    item = store.upsert(category="stable_fact", title="Sensitive record", content="User explicitly labels this sensitive",
                        source="user-request", source_evidence="User requested storage",
                        user_confirmed=True, sensitive_data=True, sensitive_storage_confirmed=True)
    assert item["content"] == "User explicitly labels this sensitive"
