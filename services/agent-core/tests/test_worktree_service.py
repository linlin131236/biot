from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import bolt_core.worktree_service as worktree_service
from bolt_core.persistence.database import Database
from bolt_core.persistence.repositories import ControlPlaneRepository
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


def test_create_task_worktree_records_git_identity_and_keeps_source_clean(git_repo: Path):
    source_head = _git(git_repo, "rev-parse", "HEAD")

    record = WorktreeService(git_repo).create_task_worktree("task-123")

    assert record.task_id == "task-123"
    assert record.source_path == git_repo.resolve()
    assert record.base_commit == source_head
    assert record.source_branch == "main"
    assert record.branch_name == "bolt/task-123"
    assert record.revision == 0
    assert record.worktree_path == (git_repo / ".bolt" / "worktrees" / "task-123").resolve()
    assert _git(record.worktree_path, "rev-parse", "HEAD") == source_head
    assert _git(record.worktree_path, "branch", "--show-current") == "bolt/task-123"
    assert _git(git_repo, "status", "--porcelain=v1") == ""


def test_create_task_worktree_rejects_dirty_source(git_repo: Path):
    (git_repo / "untracked.txt").write_text("dirty\n", encoding="utf-8")

    with pytest.raises(WorktreePolicyError, match="dirty"):
        WorktreeService(git_repo).create_task_worktree("task-dirty")


def test_create_task_worktree_rejects_existing_branch(git_repo: Path):
    _git(git_repo, "branch", "bolt/task-123")

    with pytest.raises(WorktreePolicyError, match="branch"):
        WorktreeService(git_repo).create_task_worktree("task-123")


def test_create_task_worktree_rejects_insufficient_disk_space(git_repo: Path, monkeypatch):
    class Usage:
        free = 0

    monkeypatch.setattr(
        worktree_service, "shutil", SimpleNamespace(disk_usage=lambda _path: Usage()), raising=False,
    )

    with pytest.raises(WorktreePolicyError, match="disk"):
        WorktreeService(git_repo, min_free_bytes=1).create_task_worktree("task-disk")


def test_create_task_worktree_persists_record_when_repository_is_configured(
    tmp_path: Path, git_repo: Path
):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace(git_repo)

    record = WorktreeService(
        git_repo, repository=repository, workspace_id=workspace_id,
    ).create_task_worktree("task-456")

    persisted = repository.load_task_worktree("task-456")
    assert persisted["workspace_id"] == workspace_id
    assert persisted["revision"] == 0
    assert persisted["payload"]["base_commit"] == record.base_commit
    assert persisted["payload"]["worktree_path"] == record.worktree_path.as_posix()


def test_verify_source_ready_rejects_dirty_source_after_worktree_creation(git_repo: Path):
    service = WorktreeService(git_repo)
    record = service.create_task_worktree("task-verify")
    (git_repo / "dirty.txt").write_text("dirty\n", encoding="utf-8")

    with pytest.raises(WorktreePolicyError, match="dirty"):
        service.verify_source_ready(record)


def test_verify_source_ready_rejects_changed_source_head(git_repo: Path):
    service = WorktreeService(git_repo)
    record = service.create_task_worktree("task-head")
    (git_repo / "later.txt").write_text("later\n", encoding="utf-8")
    _git(git_repo, "add", "later.txt")
    _git(git_repo, "commit", "-m", "later")

    with pytest.raises(WorktreePolicyError, match="base"):
        service.verify_source_ready(record)
