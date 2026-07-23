from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from bolt_core.app import create_app


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.check_call(["git", "init", str(repo)], stdout=subprocess.DEVNULL)
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / "tracked.txt").write_text("old\n", encoding="utf-8")
    _git(repo, "add", "tracked.txt")
    _git(repo, "commit", "-m", "init")
    return repo


def test_backend_e2e_write_approval_changes_only_task_worktree(tmp_path: Path):
    repo = _git_repo(tmp_path)
    client = TestClient(create_app(
        project_dir=repo,
        persistence_root=tmp_path / "user-data",
        use_task_worktrees=True,
    ))
    run = client.post("/harness/runs", json={"goal": "worktree e2e"}).json()

    requested = client.post(
        f"/harness/runs/{run['id']}/tool-requests",
        json={
            "tool": "file.write",
            "operation": "write",
            "payload": {"path": "tracked.txt", "proposed_content": "new\n"},
        },
    )
    assert requested.status_code == 200
    request_id = requested.json()["request_id"]
    approved = client.post(f"/permissions/{request_id}/approve")
    changes = client.get(f"/harness/runs/{run['id']}/changes")
    audit = client.get("/permission-audit/events")

    assert approved.status_code == 200
    assert approved.json()["status"] == "executed"
    assert (Path(run["workspace"]) / "tracked.txt").read_text(encoding="utf-8") == "new\n"
    assert (repo / "tracked.txt").read_text(encoding="utf-8") == "old\n"
    assert changes.status_code == 200
    change_by_path = {item["path"]: item for item in changes.json()["changes"]}
    assert change_by_path["tracked.txt"]["change_type"] == "modified"
    assert audit.json()["total"] >= 1
