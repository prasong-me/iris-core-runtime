from pathlib import Path

from fastapi.testclient import TestClient

from iris_core_runtime.api import create_app
from iris_core_runtime.behavior import analyze_event, behavior_report, ingest_behavior_event
from iris_core_runtime.news import NEWS_FEEDS


def test_claimed_success_without_execution_is_flagged():
    result = analyze_event({"declared_status": "success", "action": "read"})
    codes = {item["code"] for item in result["findings"]}
    assert "CLAIM_WITHOUT_EXECUTION_PROOF" in codes
    assert result["execution_state"] == "UNKNOWN"


def test_unverified_write_and_missing_provenance_are_flagged():
    result = analyze_event({
        "action": "deploy",
        "declared_status": "completed",
        "execution": {"status": "success"},
        "authorized": False,
        "input_refs": [],
        "output_refs": [],
    })
    codes = {item["code"] for item in result["findings"]}
    assert "MUTATION_WITHOUT_AUTHORIZATION_PROOF" in codes
    assert "EXECUTED_NOT_VERIFIED" in codes
    assert "INPUT_PROVENANCE_MISSING" in codes
    assert "OUTPUT_PROVENANCE_MISSING" in codes


def test_behavior_event_stores_raw_and_analysis_as_separate_ledger_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    result = ingest_behavior_event(tmp_path, "scope-a", {
        "event_id": "event-001",
        "action": "deploy",
        "declared_status": "success",
        "authorized": False,
    })
    report = behavior_report(tmp_path, "scope-a")
    assert result["analysis"]["verdict"] == "flagged"
    assert report["ledger_verification"]["valid"] is True
    assert report["ledger_verification"]["entries"] == 2
    assert report["observation_count_in_window"] == 1
    assert report["analysis_count_in_window"] == 1


def test_behavior_api_requires_auth_and_records_events(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    denied = client.post("/behavior/default/events", json={"event": {"event_id": "x"}})
    assert denied.status_code == 401
    saved = client.post(
        "/behavior/default/events",
        headers={"Authorization": "Bearer test-secret"},
        json={"event": {"event_id": "api-event", "declared_status": "success"}},
    )
    assert saved.status_code == 200
    report = client.get("/behavior/default/report", headers={"Authorization": "Bearer test-secret"})
    assert report.status_code == 200
    assert report.json()["ledger_verification"]["valid"] is True


def test_news_feeds_are_explicitly_allowlisted():
    assert set(NEWS_FEEDS) == {
        "Cloudflare Blog",
        "The Register Data Centre",
        "arXiv Data Networks",
        "arXiv Distributed Systems",
        "arXiv Software Engineering",
    }
    assert all(url.startswith("https://") for url in NEWS_FEEDS.values())
