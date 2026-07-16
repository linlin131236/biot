"""Atomic persistence boundary for memory admission decisions."""

from __future__ import annotations

from typing import Sequence

from bolt_core.memory_provider import MemoryKind, MemoryRecord, MemoryScope
from bolt_core.persistence.errors import (
    MemorySubjectConflictError,
    PersistenceConflictError,
)
from bolt_core.persistence.memory_records import (
    _SQLITE_INTEGER_MAX,
    _memory_record,
    _next_updated_at,
    _record_values,
    _validate_record,
    _validate_revision,
)
from bolt_core.persistence.models import validate_identifier


class MemoryAdmissionRecordsMixin:
    def list_memory_subject(
        self,
        kind: MemoryKind,
        scope: MemoryScope,
        workspace_id: str | None,
        subject_key: str,
    ) -> list[MemoryRecord]:
        _validate_subject(kind, scope, workspace_id, subject_key)
        connection = self.database.connection()
        try:
            rows = connection.execute(
                "select * from memory_records where kind = ? and scope = ? "
                "and workspace_id is ? and subject_key = ? and status = 'active' "
                "order by memory_id",
                (kind.value, scope.value, workspace_id, subject_key),
            ).fetchall()
        finally:
            connection.close()
        return [_memory_record(row) for row in rows]

    def replace_memory_subject(
        self,
        record: MemoryRecord,
        expected_active: Sequence[tuple[str, int]],
    ) -> None:
        _validate_record(record)
        expected = tuple(sorted(expected_active))
        if any(
            not isinstance(item, tuple)
            or len(item) != 2
            or not isinstance(item[0], str)
            for item in expected
        ):
            raise ValueError("invalid expected memories")
        for memory_id, revision in expected:
            validate_identifier(memory_id)
            _validate_revision(revision)
        with self.database.transaction() as connection:
            rows = connection.execute(
                "select memory_id, revision, updated_at from memory_records "
                "where kind = ? and scope = ? and workspace_id is ? and subject_key = ? "
                "and status = 'active' order by memory_id",
                (
                    record.kind.value,
                    record.scope.value,
                    record.workspace_id,
                    record.subject_key,
                ),
            ).fetchall()
            current = tuple((row["memory_id"], row["revision"]) for row in rows)
            if current != expected:
                raise MemorySubjectConflictError("memory subject conflict")
            for row in rows:
                _supersede(connection, row)
            connection.execute(
                "insert into memory_records(memory_id, kind, scope, workspace_id, "
                "source_session, source_event, subject_key, content, created_at, updated_at, "
                "importance, confidence, last_used_at, status, revision) "
                "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                _record_values(record),
            )


def _supersede(connection, row) -> None:
    if row["revision"] == _SQLITE_INTEGER_MAX:
        raise PersistenceConflictError("memory revision conflict")
    cursor = connection.execute(
        "update memory_records set status = 'superseded', updated_at = ?, "
        "revision = ? where memory_id = ? and revision = ? and status = 'active'",
        (
            _next_updated_at(row["updated_at"]),
            row["revision"] + 1,
            row["memory_id"],
            row["revision"],
        ),
    )
    if cursor.rowcount != 1:
        raise PersistenceConflictError("memory revision conflict")


def _validate_subject(
    kind: MemoryKind,
    scope: MemoryScope,
    workspace_id: str | None,
    subject_key: str,
) -> None:
    if not isinstance(kind, MemoryKind) or not isinstance(scope, MemoryScope):
        raise ValueError("invalid memory subject")
    if (scope is MemoryScope.WORKSPACE) != (workspace_id is not None):
        raise ValueError("invalid memory subject")
    if workspace_id is not None:
        validate_identifier(workspace_id)
    validate_identifier(subject_key)
