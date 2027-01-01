"""Direct adapter tests against actual scoped file owner; SDK/remote transport synthetic only."""
import asyncio
import sys
import types
from types import SimpleNamespace

import pytest

from iris_core_runtime import openai_runtime
from iris_core_runtime.agent_attempt import (
    recover_agent_attempt_output, resolve_agent_attempt,
)
from iris_core_runtime.evidence import EvidenceLedger
from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.local_agent_output import retain_local_output, recover_local_output
from iris_core_runtime.supabase_http import SupabaseHttpEvidenceLedger
from continuity_kernel.agent_events import ShellEventRuntime

REQUEST = "synthetic-request"
TEXT = "ไทย😀\n"


def install_sdk(monkeypatch, workspace, ledger):
    calls = []
    fake = types.ModuleType("agents")
    class Value:
        def __init__(self, **kw):
            self.__dict__.update(kw)
    fake.Agent = fake.FunctionTool = fake.RunConfig = Value
    fake.RunHooks = object
    async def run(agent, user_input, *, max_turns, run_config, hooks):
        rows = EvidenceLedger(workspace).read_recent(100)
        registrations = [r["payload"] for r in rows if r["event_type"] == "openai_agent_run_registered"
                         and r["payload"]["trace_id"] == run_config.trace_id]
        assert len(registrations) == 1 and registrations[0]["request_evidence_id"] == REQUEST
        calls.append(run_config.trace_id)
        await hooks.on_agent_start(None, agent)
        await asyncio.gather(*(hooks.on_llm_start(None, agent, None, []) for _ in range(3)))
        await hooks.on_agent_end(None, agent, TEXT)
        return SimpleNamespace(final_output=TEXT)
    fake.Runner = SimpleNamespace(run=run)
    monkeypatch.setitem(sys.modules, "agents", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-shim")
    monkeypatch.setenv("IRIS_OPENAI_MODEL", "synthetic-model")
    monkeypatch.setattr(openai_runtime, "get_ledger", lambda *_: ledger)
    return calls


def run_attempt(workspace):
    spec = SimpleNamespace(description="synthetic read", input_schema={"type": "object"}, handler=lambda *_: {})
    return asyncio.run(openai_runtime.execute_openai_agent(
        scope_id="lab", evidence_id=REQUEST, user_input="synthetic",
        workspace=workspace, tool_context=object(), tool_catalog={"iris_ping": spec}, granted_tool_names=["iris_ping"], max_shell_calls=0))


@pytest.mark.parametrize("mode", ["before_completion", "after_completion"])
def test_attempt_delivery_loss_recovery(monkeypatch, tmp_path, mode):
    class InterruptedLedger(EvidenceLedger):
        def append(self, event_type, payload):
            if event_type == "openai_agent_run_completed" and mode == "before_completion":
                raise RuntimeGuardError("synthetic stop before owner completion")
            result = super().append(event_type, payload)
            if event_type == "openai_agent_run_completed" and mode == "after_completion":
                raise RuntimeGuardError("synthetic completion acknowledgement lost")
            return result
    calls = install_sdk(monkeypatch, tmp_path, InterruptedLedger(tmp_path))
    with pytest.raises(RuntimeGuardError, match="synthetic"):
        run_attempt(tmp_path)
    assert len(calls) == 1
    owner = EvidenceLedger(tmp_path)
    result = recover_agent_attempt_output(tmp_path, owner, REQUEST)
    assert len(tuple((tmp_path/"agent-results").iterdir())) == 1
    if mode == "before_completion":
        assert result["status"] == "REGISTERED_OUTCOME_UNRESOLVED"
        assert "private_result" not in result
    else:
        assert result["status"] == "REGISTERED_COMPLETION_RECORDED"
        assert result["private_result"]["final_output"] == TEXT
        for i in range(101):
            owner.append("fixture", {"evidence_id": f"later-{i}"})
        assert recover_agent_attempt_output(tmp_path, owner, REQUEST)["private_result"]["final_output"] == TEXT
    assert len(calls) == 1


@pytest.mark.parametrize("mode", ["refused", "unacknowledged", "false_acknowledgement"])
def test_registration_not_read_back_prevents_provider(monkeypatch, tmp_path, mode):
    class RegistrationLedger(EvidenceLedger):
        def append(self, event_type, payload):
            if mode == "refused":
                raise RuntimeGuardError("synthetic refusal")
            if mode == "false_acknowledgement":
                return {"ok": True}
            super().append(event_type, payload)
            raise RuntimeGuardError("synthetic acknowledgement loss")
    calls = install_sdk(monkeypatch, tmp_path, RegistrationLedger(tmp_path))
    with pytest.raises(RuntimeGuardError):
        run_attempt(tmp_path)
    assert calls == []
    assert not (tmp_path/"agent-results").exists()


def test_existing_owner_distinguishes_repeat_explicit_attempts_and_source_events(monkeypatch, tmp_path):
    owner = EvidenceLedger(tmp_path)
    calls = install_sdk(monkeypatch, tmp_path, owner)
    a, b = run_attempt(tmp_path), run_attempt(tmp_path)
    assert len(calls) == 2 and a["evidence_id"] != b["evidence_id"]
    events = [r["payload"] for r in owner.read_recent(100) if r["event_type"] == "agent_runtime_event"]
    assert len(events) == 12 and len({e["evidence_id"] for e in events}) == 12
    assert {e["session_id"] for e in events} == {REQUEST}
    assert resolve_agent_attempt(owner, REQUEST)["status"] == "AMBIGUOUS_REQUEST"
    for output in (a, b):
        run = output["evidence_id"]
        assert sorted(e["event_ordinal"] for e in events if e["run_evidence_id"] == run) == list(range(1,7))
        assert recover_agent_attempt_output(tmp_path, owner, REQUEST, run)["private_result"]["final_output"] == TEXT
        assert output["ledger_events_written"] == 6 and not output["event_warnings"]
    assert resolve_agent_attempt(owner, "other", a["evidence_id"])["status"] == "ATTEMPT_ASSOCIATION_CONFLICT"
    shell_log = (tmp_path/"continuity-kernel/agent-events/sessions"/REQUEST/"events.tsv").read_text().splitlines()
    assert len(shell_log) == 13 and len({line.split("\t")[5] for line in shell_log[1:]}) == 12
    with pytest.raises(RuntimeGuardError, match="LOCAL_RESULT_ID_CONFLICT"):
        retain_local_output(tmp_path, owner, a["evidence_id"], "different bytes")
    with pytest.raises(RuntimeGuardError, match="LOCAL_FILE_OWNER_REQUIRED"):
        recover_local_output(tmp_path/"other", owner, REQUEST, a["evidence_id"])
    (tmp_path/"agent-results"/(a["evidence_id"]+".txt")).write_text("tampered")
    with pytest.raises(RuntimeGuardError, match="LOCAL_RESULT_BYTES_MISMATCH"):
        recover_agent_attempt_output(tmp_path, owner, REQUEST, a["evidence_id"])


def test_remote_window_does_not_infer_legacy_ownership_or_expose_raw_result(tmp_path):
    owner = EvidenceLedger(tmp_path)
    run = "openai-run-"+"a"*32
    owner.append("openai_agent_run_completed", {"evidence_id":run,"request_evidence_id":REQUEST,
                 "status":"model_completed","trace_id":"iris-trace-"+"b"*32,"model":"synthetic-model"})
    assert resolve_agent_attempt(owner, REQUEST)["status"] == "LEGACY_COMPLETION_RECORDED"
    class Window:
        def __init__(self, count): self.count = count
        def read_snapshot(self, limit): return {"valid": True, "entries": self.count}, owner.read_recent(limit)
    assert resolve_agent_attempt(Window(101), REQUEST)["status"] == "REQUEST_WINDOW_INCOMPLETE"
    assert resolve_agent_attempt(Window(101), REQUEST, run)["status"] == "COMPLETION_ASSOCIATION_PARTIAL"
    result = recover_agent_attempt_output(tmp_path, Window(1), REQUEST, run)
    assert result["output_status"] == "REMOTE_RESULT_OWNER_UNBOUND" and "private_result" not in result
    class HttpSpy:
        def __init__(self): self.seen = []
        def request(self, method, path, payload=None):
            assert method == "POST" and path == "/ledger/lab"
            self.seen.append(payload)
            return {"ok": True}
    spy = HttpSpy()
    recorder = ShellEventRuntime(tmp_path, "lab", REQUEST, ledger=SupabaseHttpEvidenceLedger("lab", spy), run_evidence_id=run)
    recorder.emit("probe", "OBSERVED", {"event_id":"upstream-source", "trace_id":"synthetic"})
    assert recorder.ledger_events_written == 1 and not recorder.warnings
    assert spy.seen[0]["payload"]["event_id"] == "upstream-source"
    assert spy.seen[0]["payload"]["evidence_id"].startswith("agent-event-")
