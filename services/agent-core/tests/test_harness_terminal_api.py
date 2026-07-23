from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from bolt_core.app import create_app
from bolt_core.harness import Harness
from bolt_core.persistence.database import Database
from bolt_core.persistence.repositories import ControlPlaneRepository
from bolt_core.tool_protocol import ToolRequest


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


def _spawn_terminal(client, run, command: str) -> str:
    requested = client.post(
        f"/harness/runs/{run['id']}/tool-requests",
        json={"tool": "terminal.spawn", "operation": "spawn", "payload": {"command": command}},
    ).json()
    approved = client.post(f"/permissions/{requested['request_id']}/approve").json()
    return json.loads(approved["output"])["session_id"]


def _wait_terminal(client, run, session_id: str):
    deadline = time.monotonic() + 5
    poll = client.post(f"/harness/runs/{run['id']}/terminal/{session_id}/poll")
    while poll.json()["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        poll = client.post(f"/harness/runs/{run['id']}/terminal/{session_id}/poll")
    return poll


def test_terminal_spawn_defaults_to_task_worktree_when_worktrees_are_enabled(tmp_path: Path):
    repo = _git_repo(tmp_path)
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    harness = Harness(str(repo), persistence=repository, use_task_worktrees=True)
    run = harness.create_run("run terminal in worktree")
    request = ToolRequest.create("terminal.spawn", "spawn", {
        "command": f'"{sys.executable}" -c "import os; print(os.getcwd())"',
    })
    harness.submit_tool_request(run.id, request)

    result = harness.approve_permission(request.id)
    session_id = json.loads(result.output or "{}")["session_id"]
    output = harness.terminal_poll(session_id)
    deadline = time.monotonic() + 5
    while output["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        output = harness.terminal_poll(session_id)

    assert result.status == "executed"
    assert output["status"] == "completed"
    assert Path(output["output"].strip()).resolve() == Path(run.workspace).resolve()


def test_terminal_sessions_are_bound_to_their_task_worktree(tmp_path: Path):
    repo = _git_repo(tmp_path)
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    harness = Harness(str(repo), persistence=repository, use_task_worktrees=True)
    run_a = harness.create_run("terminal owner")
    run_b = harness.create_run("terminal non-owner")
    request = ToolRequest.create("terminal.spawn", "spawn", {
        "command": f'"{sys.executable}" -c "print(123)"',
    })
    harness.submit_tool_request(run_a.id, request)
    result = harness.approve_permission(request.id)
    session_id = json.loads(result.output or "{}")["session_id"]
    output = harness.terminal_poll(session_id)

    owner_sessions = harness.terminal_list(run_a.id)
    other_sessions = harness.terminal_list(run_b.id)

    assert owner_sessions == [{
        "session_id": session_id, "status": output["status"], "command": output["command"],
        "workdir": run_a.workspace, "task_id": run_a.id, "terminal_id": session_id,
        "cwd": run_a.workspace, "runtime_id": run_a.id, "kind": "agent",
        "permission_level": "agent_approved",
    }]
    assert other_sessions == []


def test_harness_terminal_api_lists_only_run_sessions(tmp_path: Path):
    client = _client(tmp_path)
    run = client.post("/harness/runs", json={"goal": "terminal api"}).json()
    session_id = _spawn_terminal(client, run, f'"{sys.executable}" -c "print(456)"')

    response = client.get(f"/harness/runs/{run['id']}/terminal")

    assert response.status_code == 200
    sessions = response.json()["sessions"]
    assert sessions[0]["session_id"] == session_id
    assert sessions[0]["task_id"] == run["id"]
    assert sessions[0]["workdir"] == run["workspace"]


def test_harness_terminal_output_api_is_task_scoped(tmp_path: Path):
    client = _client(tmp_path)
    run_a = client.post("/harness/runs", json={"goal": "terminal owner"}).json()
    run_b = client.post("/harness/runs", json={"goal": "terminal outsider"}).json()
    session_id = _spawn_terminal(client, run_a, f'"{sys.executable}" -c "print(789)"')

    owner = client.get(f"/harness/runs/{run_a['id']}/terminal/{session_id}/output")
    outsider = client.get(f"/harness/runs/{run_b['id']}/terminal/{session_id}/output")

    assert owner.status_code == 200
    assert owner.json()["task_id"] == run_a["id"]
    assert outsider.status_code == 404


def test_harness_terminal_poll_and_kill_are_task_scoped(tmp_path: Path):
    client = _client(tmp_path)
    run_a = client.post("/harness/runs", json={"goal": "terminal owner"}).json()
    run_b = client.post("/harness/runs", json={"goal": "terminal outsider"}).json()
    command = f'"{sys.executable}" -c "import time; print(1); time.sleep(5)"'
    session_id = _spawn_terminal(client, run_a, command)

    owner_poll = client.post(f"/harness/runs/{run_a['id']}/terminal/{session_id}/poll")
    outsider_poll = client.post(f"/harness/runs/{run_b['id']}/terminal/{session_id}/poll")
    outsider_kill = client.post(f"/harness/runs/{run_b['id']}/terminal/{session_id}/kill")
    owner_kill = client.post(f"/harness/runs/{run_a['id']}/terminal/{session_id}/kill")

    assert owner_poll.status_code == 200
    assert owner_poll.json()["task_id"] == run_a["id"]
    assert outsider_poll.status_code == 404
    assert outsider_kill.status_code == 404
    assert owner_kill.status_code == 200
    assert owner_kill.json()["status"] in ("killed", "completed")


def test_harness_terminal_output_api_supports_bounded_ranges(tmp_path: Path):
    client = _client(tmp_path)
    run = client.post("/harness/runs", json={"goal": "terminal range"}).json()
    session_id = _spawn_terminal(client, run, f'"{sys.executable}" -c "print(\\"abcdef\\")"')
    _wait_terminal(client, run, session_id)

    response = client.get(
        f"/harness/runs/{run['id']}/terminal/{session_id}/output",
        params={"offset": 1, "limit": 3},
    )

    assert response.status_code == 200
    assert response.json()["output"] == "bcd"
    assert response.json()["offset"] == 1
    assert response.json()["limit"] == 3


def test_harness_terminal_stdin_api_is_task_scoped(tmp_path: Path):
    client = _client(tmp_path)
    run_a = client.post("/harness/runs", json={"goal": "terminal input owner"}).json()
    run_b = client.post("/harness/runs", json={"goal": "terminal input outsider"}).json()
    command = f'"{sys.executable}" -u -c "import sys; print(sys.stdin.readline().strip())"'
    session_id = _spawn_terminal(client, run_a, command)

    outsider = client.post(f"/harness/runs/{run_b['id']}/terminal/{session_id}/stdin",
                           json={"text": "blocked\n"})
    owner = client.post(f"/harness/runs/{run_a['id']}/terminal/{session_id}/stdin",
                        json={"text": "hello-scoped-stdin\n"})
    poll = _wait_terminal(client, run_a, session_id)

    assert outsider.status_code == 404
    assert owner.status_code == 200
    assert owner.json()["task_id"] == run_a["id"]
    assert poll.json()["status"] == "completed"
    assert "hello-scoped-stdin" in poll.json()["output"]


def test_harness_terminal_resize_api_is_task_scoped(tmp_path: Path):
    client = _client(tmp_path)
    run_a = client.post("/harness/runs", json={"goal": "terminal resize owner"}).json()
    run_b = client.post("/harness/runs", json={"goal": "terminal resize outsider"}).json()
    session_id = _spawn_terminal(client, run_a, f'"{sys.executable}" -c "import time; time.sleep(5)"')

    outsider = client.post(f"/harness/runs/{run_b['id']}/terminal/{session_id}/resize",
                           json={"cols": 120, "rows": 40})
    owner = client.post(f"/harness/runs/{run_a['id']}/terminal/{session_id}/resize",
                        json={"cols": 120, "rows": 40})
    kill = client.post(f"/harness/runs/{run_a['id']}/terminal/{session_id}/kill")

    assert outsider.status_code == 404
    assert owner.status_code == 200
    assert owner.json()["task_id"] == run_a["id"]
    assert owner.json()["cols"] == 120
    assert owner.json()["rows"] == 40
    assert owner.json()["resize_supported"] is False
    assert kill.status_code == 200


def test_harness_terminal_sessions_include_runtime_identity_metadata(tmp_path: Path):
    client = _client(tmp_path)
    run = client.post("/harness/runs", json={"goal": "terminal identity"}).json()
    session_id = _spawn_terminal(client, run, f'"{sys.executable}" -c "print(321)"')
    listed = client.get(f"/harness/runs/{run['id']}/terminal").json()["sessions"][0]

    assert listed["terminal_id"] == session_id
    assert listed["task_id"] == run["id"]
    assert listed["runtime_id"] == run["id"]
    assert listed["cwd"] == run["workspace"]
    assert listed["permission_level"] == "agent_approved"
    assert listed["kind"] == "agent"
    assert "output" not in listed
