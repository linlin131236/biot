from __future__ import annotations

import subprocess
from pathlib import Path

from bolt_core.app import create_app


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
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


def test_app_can_wire_harness_runs_to_task_worktrees(tmp_path: Path):
    repo = _git_repo(tmp_path)
    data_root = tmp_path / "user-data"
    app = create_app(
        project_dir=repo,
        persistence_root=data_root,
        use_task_worktrees=True,
    )

    run = app.state.harness.create_run("edit through app")

    assert Path(run.workspace).resolve().is_relative_to((repo / ".bolt" / "worktrees").resolve())
    persisted = app.state.persistence.load_task_worktree(run.id)
    assert persisted["payload"]["worktree_path"] == Path(run.workspace).as_posix()
    assert _git(repo, "status", "--porcelain=v1") == ""
