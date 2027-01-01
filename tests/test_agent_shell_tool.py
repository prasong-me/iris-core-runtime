import asyncio
import json
import sys
import types
from types import SimpleNamespace


def test_agent_can_call_bounded_shell_tool_and_receives_results(monkeypatch, tmp_path):
    from iris_core_runtime import openai_runtime

    class FakeFunctionTool:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class FakeAgent:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class FakeRunConfig:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class FakeRunHooks:
        pass

    class Ledger:
        def __init__(self):
            self.entries = []

        def append(self, event, payload):
            self.entries.append({"event_type": event, "payload": payload})

        def verify(self):
            return {"valid": True, "entries": len(self.entries)}

        def read_recent(self, limit):
            return self.entries[-limit:]

        def read_snapshot(self, limit):
            return self.verify(), self.read_recent(limit)

    ledger = Ledger()
    executed = []

    async def fake_shell_run(self, command_id, run_id):
        executed.append((command_id, run_id, self.scope_id, str(self.workspace)))
        return {
            "status": "SUCCESS",
            "command_id": command_id,
            "run_id": run_id,
            "exit_code": 0,
            "output": f"executed {command_id}",
            "output_sha256": "a" * 64,
        }

    async def fake_runner_run(agent, user_input, *, max_turns, run_config, hooks):
        tool = next(item for item in agent.tools if item.name == "ck_shell_run")
        outputs = []
        for index, command_id in enumerate(("git-status", "arbitrary-shell", "compile", "tests")):
            raw = json.dumps({"command_id": command_id})
            context = SimpleNamespace(tool_call_id=f"shell-call-{index}", tool_arguments=raw)
            await hooks.on_tool_start(context, agent, tool)
            result = await tool.on_invoke_tool(context, raw)
            await hooks.on_tool_end(context, agent, tool, result)
            outputs.append(json.loads(result))
        final = json.dumps(outputs)
        await hooks.on_agent_start(None, agent)
        await hooks.on_agent_end(None, agent, final)
        return SimpleNamespace(final_output=final)

    fake_agents = types.ModuleType("agents")
    fake_agents.Agent = FakeAgent
    fake_agents.FunctionTool = FakeFunctionTool
    fake_agents.RunConfig = FakeRunConfig
    fake_agents.RunHooks = FakeRunHooks
    fake_agents.Runner = SimpleNamespace(run=fake_runner_run)
    monkeypatch.setitem(sys.modules, "agents", fake_agents)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("IRIS_OPENAI_MODEL", "test")
    monkeypatch.setattr(openai_runtime, "get_ledger", lambda *_: ledger)
    monkeypatch.setattr(openai_runtime, "storage_backend_name", lambda _: "test")
    monkeypatch.setattr(openai_runtime.ShellEventRuntime, "run_command_async", fake_shell_run)

    result = asyncio.run(
        openai_runtime.execute_openai_agent(
            scope_id="scope-a",
            evidence_id="shell-agent-test",
            user_input="Run the safe diagnostics",
            workspace=tmp_path,
            tool_context=object(),
            tool_catalog={},
            granted_tool_names=[],
            max_shell_calls=2,
        )
    )

    assert len(executed) == 2
    assert [item[0] for item in executed] == ["git-status", "compile"]
    assert all(item[2] == "scope-a" for item in executed)
    assert all(item[3] == str(tmp_path.resolve()) for item in executed)
    assert result["shell_calls"] == 2
    assert result["tool_calls_observed"] == 4
    outputs = json.loads(result["final_output"])
    assert outputs[0]["status"] == "SUCCESS"
    assert outputs[1]["error"] == "SHELL_COMMAND_NOT_ALLOWLISTED"
    assert outputs[2]["status"] == "SUCCESS"
    assert outputs[3]["error"] == "SHELL_CALL_LIMIT_REACHED"
    assert result["evidence_read_back"] is True
