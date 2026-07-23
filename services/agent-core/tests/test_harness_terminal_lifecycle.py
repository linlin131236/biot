from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from bolt_core.app import create_app


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return result.stdout.strip()


def _git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "bolt-test@example.invalid")
    _git(repo, "config", "user.name", "Bolt Test")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "initial")
    return repo


def _client(tmp_path: Path):
    repo = _git_repo(tmp_path)
    return TestClient(create_app(project_dir=repo, persistence_root=tmp_path / "user-data", use_task_worktrees=True))


def _spawn_sleep(client, run) -> str:
    response = client.post(
        f"/harness/runs/{run['id']}/tool-requests",
        json={
            "tool": "terminal.spawn", "operation": "spawn",
            "payload": {"command": f'"{sys.executable}" -c "import time; time.sleep(5)"'},
        },
    ).json()
    approved = client.post(f"/permissions/{response['request_id']}/approve").json()
    return json.loads(approved["output"])["session_id"]


def test_harness_close_run_kills_active_terminal_sessions(tmp_path: Path):
    client = _client(tmp_path)
    run = client.post("/harness/runs", json={"goal": "terminal close"}).json()
    session_id = _spawn_sleep(client, run)

    closed = client.post(f"/harness/runs/{run['id']}/close")
    sessions = client.get(f"/harness/runs/{run['id']}/terminal").json()["sessions"]

    assert closed.status_code == 200
    assert closed.json()["closed_terminals"] == 1
    assert sessions[0]["session_id"] == session_id
    assert sessions[0]["status"] == "killed"


def test_harness_close_run_blocks_new_tool_agent_and_terminal_writes(tmp_path: Path):
    client = _client(tmp_path)
    run = client.post("/harness/runs", json={"goal": "terminal close blocked"}).json()
    session_id = _spawn_sleep(client, run)

    closed = client.post(f"/harness/runs/{run['id']}/close")
    new_tool = client.post(
        f"/harness/runs/{run['id']}/tool-requests",
        json={"tool": "web.search", "operation": "search", "payload": {"query": "after close"}},
    )
    agent_step = client.post(f"/harness/runs/{run['id']}/agent-steps")
    stdin = client.post(f"/harness/runs/{run['id']}/terminal/{session_id}/stdin",
                        json={"text": "after-close\n"})
    output = client.get(f"/harness/runs/{run['id']}/terminal/{session_id}/output")

    assert closed.status_code == 200
    assert new_tool.status_code == 409
    assert agent_step.status_code == 409
    assert stdin.status_code == 409
    assert output.status_code == 200
