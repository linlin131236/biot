from __future__ import annotations

import subprocess
from pathlib import Path

from bolt_core.harness import Harness
from bolt_core.persistence.database import Database
from bolt_core.persistence.repositories import ControlPlaneRepository


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, check=True, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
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


def test_harness_creates_task_worktree_when_enabled_and_persists_record(tmp_path: Path):
    repo = _git_repo(tmp_path)
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    harness = Harness(str(repo), persistence=repository, use_task_worktrees=True)

    run = harness.create_run("edit safely")

    assert Path(run.workspace).resolve().is_relative_to((repo / ".bolt" / "worktrees").resolve())
    assert Path(run.workspace, "README.md").read_text(encoding="utf-8") == "hello\n"
    persisted = repository.load_task_worktree(run.id)
    assert persisted["workspace_id"] == harness._workspace_id
    assert persisted["payload"]["worktree_path"] == Path(run.workspace).as_posix()
    assert _git(repo, "status", "--porcelain=v1") == ""
