from pathlib import Path
import os
from fastapi.testclient import TestClient
from iris.api import app, controller, evidence

client = TestClient(app)
client.post("/auth/login", json={"password": "test-password-123"})

def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

def test_capability_discovery_reports_runtime_binding():
    response = client.get("/v1/capabilities")
    assert response.status_code == 200
    data = response.json()
    assert any(item["id"] == "hello" for item in data["skills"])
    echo = next(item for item in data["tools"] if item["id"] == "echo")
    assert echo["runtime_available"] is True
    assert echo["handler_status"] == "BOUND"
    assert echo["configuration_status"] == "READY"
    assert echo["capability_status"] == "CALLABLE"
    assert echo["adapter"]["adapter_type"] == "local_python"
    assert echo["adapter"]["binding_status"] == "BOUND"
    command = next(item for item in data["tools"] if item["id"] == "command_exec")
    assert command["handler_status"] == "BOUND"
    assert command["configuration_status"] == "MISSING_CONFIGURATION"
    assert command["callable"] is False
    assert command["adapter"]["adapter_type"] == "host_command"
    assert "command_exec" not in data["callable_tools"]
    assert data["integration_readiness"]["mcp_stdio_transport"] == "IMPLEMENTED"
    assert data["integration_readiness"]["mcp_http_transport"] == "NOT_IMPLEMENTED"
    assert "echo" in data["runtime_handlers"]

def test_permission_required_and_failure_is_recorded(monkeypatch):
    from iris.auth import COOKIE_NAME
    monkeypatch.setenv("IRIS_ADMIN_PERMISSIONS", "")
    restricted_client = TestClient(app)
    restricted_client.post("/auth/login", json={"password": "test-password-123"})
    before = len(evidence.list())
    response = restricted_client.post("/v1/tasks", json={
        "skill_id": "hello", "input": {"message": "test"},
        "requested_permissions": ["execute"]
    })
    assert response.status_code == 403
    rows = evidence.list()[before:]
    assert any(row.get("event_type") == "PERMISSION_CHECK" and row["details"]["passed"] is False for row in rows)
    assert any(row.get("event_type") == "TASK_FAILED" for row in rows)
    assert any(row.get("record_type") == "task_failure" and row["error_code"] == "PERMISSION_DENIED" for row in rows)

def test_task_execution_records_full_lifecycle():
    before = len(evidence.list())
    response = client.post("/v1/tasks", json={
        "skill_id": "hello", "input": {"message": "IRIS online"},
        "requested_permissions": ["execute"]
    })
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "succeeded"
    assert body["output"]["message"] == "IRIS online"
    assert body["evidence_id"]
    rows = evidence.list()[before:]
    events = [row for row in rows if row.get("record_type") == "lifecycle_event"]
    names = [row["event_type"] for row in events]
    for expected in ["TASK_ACCEPTED", "CAPABILITY_DISCOVERY", "ROUTE_SELECTION",
                     "PERMISSION_CHECK", "WORKSPACE_CREATED", "EXECUTION_STARTED",
                     "EXECUTION_SUCCEEDED", "TASK_DELIVERED"]:
        assert expected in names
    assert len({row["event_id"] for row in events}) == len(events)
    assert len({row["evidence_id"] for row in rows}) == len(rows)

def test_unknown_skill_is_recorded_as_failure():
    before = len(evidence.list())
    response = client.post("/v1/tasks", json={
        "skill_id": "missing-skill", "input": {}, "requested_permissions": []
    })
    assert response.status_code == 404
    rows = evidence.list()[before:]
    failure = next(row for row in rows if row.get("record_type") == "task_failure")
    assert failure["error_code"] == "NOT_FOUND"



def test_awpic_package_create_and_checklist_lifecycle():
    created = client.post('/v1/awpic/packages', json={
        'title': 'Review evidence module',
        'goal': 'Find and report evidence integrity issues',
        'recipient': 'Copilot',
        'instructions': 'Inspect the assigned files; do not modify originals.',
        'scope': 'EvidenceStore and tests',
        'exclusions': 'No deployment',
        'expected_outputs': ['Review report'],
        'acceptance_criteria': ['Every finding has evidence'],
        'checklist': ['Read source', 'Run tests'],
    })
    assert created.status_code == 200
    package = created.json()
    assert package['status'] == 'GENERATED'
    assert package['dispatch_status'] == 'NOT_AVAILABLE'
    assert package['sent_at'] is None
    assert package['work_package_id'].startswith('wp_')
    assert package['checklist'][0]['checklist_item_id'].startswith('wpc_')

    package_id = package['work_package_id']
    item_id = package['checklist'][0]['checklist_item_id']
    updated = client.patch(f'/v1/awpic/packages/{package_id}/checklist/{item_id}',
                           json={'completed': True})
    assert updated.status_code == 200
    assert updated.json()['checklist'][0]['status'] == 'COMPLETED'
    assert updated.json()['revision'] == 2

    listed = client.get('/v1/awpic/packages')
    assert listed.status_code == 200
    assert any(x['work_package_id'] == package_id for x in listed.json()['items'])


def test_awpic_assign_does_not_claim_dispatch():
    created = client.post('/v1/awpic/packages', json={
        'title': 'Assign review', 'goal': 'Review module', 'recipient': 'ChatGPT',
        'instructions': 'Review and return findings.', 'checklist': ['Inspect source']
    })
    package_id = created.json()['work_package_id']
    assigned = client.post(f'/v1/awpic/packages/{package_id}/assign',
                           json={'recipient': 'Copilot'})
    assert assigned.status_code == 200
    assert assigned.json()['status'] == 'ASSIGNED'
    assert assigned.json()['dispatch_status'] == 'NOT_SENT'
    assert assigned.json()['sent_at'] is None


def test_awpic_unknown_package_returns_404():
    response = client.get('/v1/awpic/packages/wp_missing')
    assert response.status_code == 404


def test_evidence_system_metadata_cannot_be_overridden():
    generated_id = evidence.record({
        'record_type': 'metadata_integrity_probe',
        'evidence_id': 'forged',
        'created_at': '1900-01-01T00:00:00+00:00',
    })
    row = next(x for x in evidence.list() if x.get('evidence_id') == generated_id)
    assert row['evidence_id'] != 'forged'
    assert row['created_at'] != '1900-01-01T00:00:00+00:00'


def test_awpic_composition_identity_is_stable_for_same_structure(tmp_path):
    from iris.awpic import AWPICStore
    store = AWPICStore(tmp_path)
    first = store.create({'title': 'A', 'goal': 'G', 'recipient': 'AI 1',
                          'instructions': 'Do it', 'recipient_role': 'REVIEWER',
                          'checklist': ['one', 'two']})
    second = store.create({'title': 'B', 'goal': 'Other', 'recipient': 'AI 2',
                           'instructions': 'Do other', 'recipient_role': 'REVIEWER',
                           'checklist': ['alpha', 'beta']})
    assert first['composition_id'] == second['composition_id']
    assert first['composition_fingerprint'] == second['composition_fingerprint']
    assert first['work_package_id'] != second['work_package_id']
    assert first['instance_id'] != second['instance_id']


def test_provider_capability_is_not_claimed_callable_without_live_verification():
    from iris.auth import COOKIE_NAME
    response = client.get("/v1/capabilities")
    data = response.json()
    provider = next(item for item in data["tools"] if item["id"] == "ai_provider_dispatch")
    assert provider["handler_status"] == "BOUND"
    assert provider["connectivity_status"] == "NOT_CHECKED"
    assert provider["capability_status"] in {"CONFIGURATION_REQUIRED", "CONFIGURED_NOT_VERIFIED"}
    assert provider["callable"] is False
    assert "ai_provider_dispatch" not in data["callable_tools"]
