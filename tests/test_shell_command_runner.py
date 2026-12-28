import os
import subprocess
from pathlib import Path


def test_runner_executes_allowlisted_command_and_records_both_boundaries(tmp_path):
    script = Path(__file__).parents[1] / "continuity_kernel" / "runtime" / "continuity-agent-runtime.sh"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "README.md").write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(workspace)], check=True)
    runtime_home = tmp_path / "runtime"
    env = {
        **os.environ,
        "CK_HOME": str(runtime_home),
        "CK_SESSION": "scope-a/task-2",
        "CK_WORKSPACE": str(workspace),
    }

    result = subprocess.run(
        ["sh", str(script), "run", "git-status", "run-safe-1"],
        env=env,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert "RUN_ID=run-safe-1" in result.stdout
    assert "README.md" in result.stdout

    session = runtime_home / "sessions" / "scope-a_task-2"
    events = (session / "events.tsv").read_text(encoding="utf-8")
    assert "command_started" in events
    assert "command_completed" in events
    assert "EXIT_0" in events
    output = session / "runs" / "run-safe-1.log"
    assert "README.md" in output.read_text(encoding="utf-8")


def test_runner_blocks_unknown_commands_without_creating_run_output(tmp_path):
    script = Path(__file__).parents[1] / "continuity_kernel" / "runtime" / "continuity-agent-runtime.sh"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    runtime_home = tmp_path / "runtime"
    env = {
        **os.environ,
        "CK_HOME": str(runtime_home),
        "CK_SESSION": "scope-b/task-3",
        "CK_WORKSPACE": str(workspace),
    }

    result = subprocess.run(
        ["sh", str(script), "run", "arbitrary-shell", "run-blocked-1"],
        env=env,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 64
    assert "BLOCKED_COMMAND" in result.stderr
    session = runtime_home / "sessions" / "scope-b_task-3"
    assert not (session / "runs" / "run-blocked-1.log").exists()
    assert "command_blocked" in (session / "events.tsv").read_text(encoding="utf-8")


def test_runner_rejects_relative_workspace_and_duplicate_run_id(tmp_path):
    script = Path(__file__).parents[1] / "continuity_kernel" / "runtime" / "continuity-agent-runtime.sh"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    subprocess.run(["git", "init", "-q", str(workspace)], check=True)
    runtime_home = tmp_path / "runtime"
    base_env = {**os.environ, "CK_HOME": str(runtime_home), "CK_SESSION": "scope-c"}

    relative = subprocess.run(
        ["sh", str(script), "run", "git-status", "run-relative"],
        env={**base_env, "CK_WORKSPACE": "relative/path"},
        text=True,
        capture_output=True,
    )
    assert relative.returncode == 64

    env = {**base_env, "CK_WORKSPACE": str(workspace)}
    first = subprocess.run(["sh", str(script), "run", "git-status", "same-id"], env=env, text=True, capture_output=True)
    second = subprocess.run(["sh", str(script), "run", "git-status", "same-id"], env=env, text=True, capture_output=True)
    assert first.returncode == 0
    assert second.returncode == 73
    assert "CK_RUN_ID_ALREADY_EXISTS" in second.stderr
