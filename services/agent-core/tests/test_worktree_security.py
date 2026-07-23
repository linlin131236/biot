from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from bolt_core.worktree_service import WorktreePolicyError, WorktreeService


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


@pytest.fixture()
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "bolt-test@example.invalid")
    _git(repo, "config", "user.name", "Bolt Test")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "initial")
    return repo


@pytest.mark.parametrize(
    "task_id",
    [
        "../escape",
        "nested/path",
        "CON",
        "aux.txt",
        "task:bad",
        "task\u202eexe",
        ".hidden",
    ],
)
def test_task_worktree_name_rejects_path_traversal_devices_and_confusables(
    git_repo: Path, task_id: str
):
    with pytest.raises(WorktreePolicyError):
        WorktreeService(git_repo).create_task_worktree(task_id)


def test_task_worktree_rejects_non_git_directory(tmp_path: Path):
    workspace = tmp_path / "not-git"
    workspace.mkdir()

    with pytest.raises(WorktreePolicyError, match="git"):
        WorktreeService(workspace).create_task_worktree("task-123")


def test_task_worktree_rejects_reparse_or_symlink_worktree_root(git_repo: Path, tmp_path: Path):
    worktree_root = git_repo / ".bolt" / "worktrees"
    worktree_root.parent.mkdir()
    try:
        worktree_root.symlink_to(tmp_path / "outside", target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation unavailable on this platform")

    with pytest.raises(WorktreePolicyError, match="worktree root"):
        WorktreeService(git_repo).create_task_worktree("task-123")
