from __future__ import annotations

from pathlib import Path

import pytest

from bolt_core.persistence.database import Database
from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.repositories import ControlPlaneRepository
from bolt_core.worktree_models import TaskWorktreeRecord


def _repository(tmp_path):
    return ControlPlaneRepository(Database.open(tmp_path / "user-data"))


def _record(task_id: str = "task_123") -> TaskWorktreeRecord:
    return TaskWorktreeRecord(
        task_id=task_id,
        source_path=Path("C:/Projects/App"),
        worktree_path=Path("C:/Projects/App/.bolt/worktrees/task_123"),
        base_commit="a" * 40,
        source_branch="main",
        branch_name=f"bolt/{task_id}",
        revision=0,
    )


def test_worktree_record_persists_across_repository_instances(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/App")

    repository.save_task_worktree(workspace_id, _record())

    reloaded = _repository(tmp_path).load_task_worktree("task_123")
    assert reloaded["task_id"] == "task_123"
    assert reloaded["workspace_id"] == workspace_id
    assert reloaded["revision"] == 0
    assert reloaded["payload"]["base_commit"] == "a" * 40
    assert reloaded["payload"]["branch_name"] == "bolt/task_123"
    assert reloaded["payload"]["worktree_path"].endswith("/.bolt/worktrees/task_123")


def test_worktree_records_are_scoped_by_workspace(tmp_path):
    repository = _repository(tmp_path)
    workspace_a = repository.save_workspace("C:/Projects/A")
    workspace_b = repository.save_workspace("C:/Projects/B")
    repository.save_task_worktree(workspace_a, _record("task_a"))
    repository.save_task_worktree(workspace_b, _record("task_b"))

    assert [item["task_id"] for item in repository.list_task_worktrees(workspace_a)] == ["task_a"]
    assert [item["task_id"] for item in repository.list_task_worktrees(workspace_b)] == ["task_b"]


def test_worktree_revision_update_uses_cas(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/App")
    repository.save_task_worktree(workspace_id, _record())

    updated = repository.update_task_worktree_revision("task_123", expected_revision=0)
    assert updated["revision"] == 1

    with pytest.raises(PersistenceConflictError):
        repository.update_task_worktree_revision("task_123", expected_revision=0)
