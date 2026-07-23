"""Transactional records for task-scoped Git worktrees."""

from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
import re

from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.models import validate_identifier, validate_json_object, validate_workspace_path
from bolt_core.worktree_models import TaskWorktreeRecord

_SQLITE_INTEGER_MAX = 2**63 - 1
_COMMIT = re.compile(r"[0-9a-fA-F]{40,64}")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _validate_revision(value: object) -> None:
    if type(value) is not int or not 0 <= value <= _SQLITE_INTEGER_MAX:
        raise ValueError("expected a non-negative SQLite integer")


class WorktreeRecordsMixin:
    def save_task_worktree(self, workspace_id: str, record: TaskWorktreeRecord) -> None:
        validate_identifier(workspace_id)
        validate_identifier(record.task_id)
        _validate_revision(record.revision)
        payload = _worktree_payload(record)
        serialized = validate_json_object(payload)
        now = _now()
        with self.database.transaction() as connection:
            connection.execute(
                "insert into task_worktrees(task_id, workspace_id, revision, payload_json, created_at, updated_at) "
                "values (?, ?, ?, ?, ?, ?)",
                (record.task_id, workspace_id, record.revision, serialized, now, now),
            )

    def load_task_worktree(self, task_id: str) -> dict:
        validate_identifier(task_id)
        connection = self.database.connection()
        try:
            row = connection.execute(
                "select task_id, workspace_id, revision, payload_json, created_at, updated_at "
                "from task_worktrees where task_id = ?",
                (task_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise KeyError(task_id)
        return _record(row)

    def list_task_worktrees(self, workspace_id: str) -> list[dict]:
        validate_identifier(workspace_id)
        connection = self.database.connection()
        try:
            rows = connection.execute(
                "select task_id, workspace_id, revision, payload_json, created_at, updated_at "
                "from task_worktrees where workspace_id = ? order by created_at, task_id",
                (workspace_id,),
            ).fetchall()
        finally:
            connection.close()
        return [_record(row) for row in rows]

    def update_task_worktree_revision(self, task_id: str, expected_revision: int) -> dict:
        validate_identifier(task_id)
        _validate_revision(expected_revision)
        now = _now()
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "update task_worktrees set revision = revision + 1, updated_at = ? "
                "where task_id = ? and revision = ? and revision < ?",
                (now, task_id, expected_revision, _SQLITE_INTEGER_MAX),
            )
        if cursor.rowcount != 1:
            raise PersistenceConflictError("task worktree revision conflict")
        return self.load_task_worktree(task_id)


def _worktree_payload(record: TaskWorktreeRecord) -> dict:
    source_path = validate_workspace_path(record.source_path)
    worktree_path = validate_workspace_path(record.worktree_path)
    if _COMMIT.fullmatch(record.base_commit) is None:
        raise ValueError("invalid base commit")
    if not record.source_branch:
        raise ValueError("invalid source branch")
    if not record.branch_name.startswith("bolt/"):
        raise ValueError("invalid task branch")
    return {
        "source_path": Path(source_path).as_posix(),
        "worktree_path": Path(worktree_path).as_posix(),
        "base_commit": record.base_commit.lower(),
        "source_branch": record.source_branch,
        "branch_name": record.branch_name,
    }


def _record(row) -> dict:
    record = dict(row)
    record["payload"] = json.loads(record.pop("payload_json"))
    return record
