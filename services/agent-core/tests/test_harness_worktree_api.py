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
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "init")
    return repo


def test_harness_worktree_api_returns_persisted_record(tmp_path: Path):
    repo = _git_repo(tmp_path)
    app = create_app(
        project_dir=repo,
        persistence_root=tmp_path / "user-data",
        use_task_worktrees=True,
    )
    client = TestClient(app)

    create_response = client.post("/harness/runs", json={"goal": "api worktree"})
    assert create_response.status_code == 200
    run = create_response.json()

    response = client.get(f"/harness/runs/{run['id']}/worktree")

    assert response.status_code == 200
    payload = response.json()
    assert payload["task_id"] == run["id"]
    assert payload["worktree_path"] == run["workspace"].replace("\\", "/")
    assert payload["source_path"] == repo.as_posix()
    assert payload["branch"].endswith(run["id"])


def test_harness_worktree_api_returns_404_without_task_worktree(tmp_path: Path):
    repo = _git_repo(tmp_path)
    app = create_app(project_dir=repo, persistence_root=tmp_path / "user-data")
    client = TestClient(app)

    create_response = client.post("/harness/runs", json={"goal": "no worktree"})
    assert create_response.status_code == 200
    run = create_response.json()

    response = client.get(f"/harness/runs/{run['id']}/worktree")

    assert response.status_code == 404
    assert response.json()["detail"] == "worktree_not_found"
