from iris_core_runtime.autonomous import (
    RECOVERY_MIGRATION,
    SCHEMA,
    recovery_status_for_failure,
)


def test_retryable_failure_enters_recovery_pending():
    assert recovery_status_for_failure(1, 3) == "recovery_pending"
    assert recovery_status_for_failure(2, 3) == "recovery_pending"


def test_exhausted_retry_budget_enters_recovery_failed():
    assert recovery_status_for_failure(3, 3) == "recovery_failed"


def test_recovery_schema_preserves_running_jobs_and_migrates_legacy_failures():
    migration = RECOVERY_MIGRATION
    assert "DROP CONSTRAINT IF EXISTS iris_autonomous_jobs_status_check" in migration
    assert "WHERE status='failed'" in migration
    assert "'recovery_pending'" in migration
    assert "'recovering'" in migration
    assert "'recovery_failed'" in migration
    assert "existing_definition" in migration
    assert "DO $recovery$" in migration
    assert "$recovery$;" in migration
    assert "'failed'" not in SCHEMA


def test_news_collection_partial_failure_enters_recovery():
    from iris_core_runtime.news import collection_recovery_state

    result = collection_recovery_state(
        errors=[{"source": "feed-a", "error": "TimeoutError"}],
        collected=[{"evidence_id": "news-1"}],
    )
    assert result["status"] == "recovery_pending"
    assert result["partial_success"] is True
    assert result["recovery"]["retryable"] is True
    assert result["recovery"]["failed_sources"] == ["feed-a"]


def test_news_collection_without_errors_is_collected():
    from iris_core_runtime.news import collection_recovery_state

    result = collection_recovery_state([], [{"evidence_id": "news-1"}])
    assert result == {"status": "collected", "partial_success": False, "recovery": None}
