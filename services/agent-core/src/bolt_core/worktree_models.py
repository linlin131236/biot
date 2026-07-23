"""Data models for task-scoped Git worktrees."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TaskWorktreeRecord:
    task_id: str
    source_path: Path
    worktree_path: Path
    base_commit: str
    source_branch: str
    branch_name: str
    revision: int = 0
