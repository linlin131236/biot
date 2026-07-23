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


def test_harness_changes_api_returns_structured_worktree_diff(tmp_path: Path):
    repo = _git_repo(tmp_path)
    app = create_app(
        project_dir=repo,
        persistence_root=tmp_path / "user-data",
        use_task_worktrees=True,
    )
    client = TestClient(app)
    run = client.post("/harness/runs", json={"goal": "diff api"}).json()
    worktree = Path(run["workspace"])
    (worktree / "tracked.txt").write_text("new\n", encoding="utf-8")
    (worktree / "added.txt").write_text("added\n", encoding="utf-8")
    (worktree / "binary.bin").write_bytes(b"\x00\x01")

    response = client.get(f"/harness/runs/{run['id']}/changes")

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_id"] == run["id"]
    changes = {item["path"]: item for item in payload["changes"]}
    assert changes["tracked.txt"]["change_type"] == "modified"
    assert changes["added.txt"]["change_type"] == "added"
    assert changes["binary.bin"]["is_binary"] is True
    assert (repo / "tracked.txt").read_text(encoding="utf-8") == "old\n"
