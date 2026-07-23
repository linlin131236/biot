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


def _spawn_terminal(client, run) -> str:
    requested = client.post(
        f"/harness/runs/{run['id']}/tool-requests",
        json={
            "tool": "terminal.spawn", "operation": "spawn",
            "payload": {"command": f'"{sys.executable}" -c "print(123)"'},
        },
    ).json()
    approved = client.post(f"/permissions/{requested['request_id']}/approve").json()
    return json.loads(approved["output"])["session_id"]


def test_legacy_terminal_routes_are_read_only_and_do_not_expose_cross_task_output(tmp_path: Path):
    client = _client(tmp_path)
    run = client.post("/harness/runs", json={"goal": "legacy terminal"}).json()
    session_id = _spawn_terminal(client, run)

    listing = client.get("/terminal")
    output = client.get(f"/terminal/{session_id}/output")
    poll = client.post(f"/terminal/{session_id}/poll")
    kill = client.post(f"/terminal/{session_id}/kill")

    assert listing.status_code == 410
    assert output.status_code == 410
    assert poll.status_code == 410
    assert kill.status_code == 410
