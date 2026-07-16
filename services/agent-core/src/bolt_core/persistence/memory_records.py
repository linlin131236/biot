"""Durable Bolt-owned long-term memory records."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import re
from typing import Mapping

from bolt_core.memory_policy import validate_memory_content
from bolt_core.memory_provider import MemoryKind, MemoryRecord, MemoryScope, MemoryStatus
from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.models import validate_identifier


_SQLITE_INTEGER_MAX = 2**63 - 1
_MUTABLE_FIELDS = frozenset(
    {"content", "importance", "confidence", "last_used_at", "status"}
)


class MemoryRecordsMixin:
    def save_memory(self, record: MemoryRecord) -> None:
        _validate_record(record)
        if record.revision != 0:
            raise ValueError("invalid initial memory revision")
        with self.database.transaction() as connection:
            connection.execute(
                "insert into memory_records(memory_id, kind, scope, workspace_id, "
                "source_session, source_event, subject_key, content, created_at, updated_at, importance, "
                "confidence, last_used_at, status, revision) "
                "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                _record_values(record),
            )

    def load_memory(
        self, memory_id: str, workspace_id: str | None
    ) -> MemoryRecord:
        validate_identifier(memory_id)
        scope_sql, scope_params = _scope_filter(workspace_id)
        connection = self.database.connection()
        try:
            row = connection.execute(
                "select * from memory_records where memory_id = ? and " + scope_sql,
                (memory_id, *scope_params),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise KeyError(memory_id)
        return _memory_record(row)

    def list_memories(
        self, workspace_id: str | None, *, limit: int = 100
    ) -> list[MemoryRecord]:
        if type(limit) is not int or not 0 < limit <= 100:
            raise ValueError("invalid memory list limit")
        if workspace_id is not None:
            validate_identifier(workspace_id)
            where = "workspace_id = ? or scope = 'user_global'"
            params: tuple[object, ...] = (workspace_id,)
        else:
            where = "scope = 'user_global'"
            params = ()
        connection = self.database.connection()
        try:
            rows = connection.execute(
                "select * from memory_records where (" + where + ") "
                "order by case scope when 'workspace' then 0 else 1 end, created_at, memory_id "
                "limit ?",
                (*params, limit),
            ).fetchall()
        finally:
            connection.close()
        return [_memory_record(row) for row in rows]

    def update_memory(
        self,
        memory_id: str,
        workspace_id: str | None,
        expected_revision: int,
        changes: Mapping[str, object],
    ) -> MemoryRecord:
        validate_identifier(memory_id)
        scope_sql, scope_params = _scope_filter(workspace_id)
        _validate_revision(expected_revision)
        if not changes or not set(changes) <= _MUTABLE_FIELDS:
            raise ValueError("invalid memory update")
        current = self.load_memory(memory_id, workspace_id)
        if current.revision != expected_revision or expected_revision == _SQLITE_INTEGER_MAX:
            raise PersistenceConflictError("memory revision conflict")
        candidate = replace(
            current,
            **dict(changes),
            updated_at=_next_updated_at(current.updated_at),
            revision=expected_revision + 1,
        )
        _validate_record(candidate)
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "update memory_records set scope = ?, workspace_id = ?, content = ?, "
                "updated_at = ?, importance = ?, confidence = ?, last_used_at = ?, status = ?, "
                "revision = ? where memory_id = ? and revision = ? and revision < ? and "
                + scope_sql,
                (
                    candidate.scope.value,
                    candidate.workspace_id,
                    candidate.content,
                    candidate.updated_at,
                    candidate.importance,
                    candidate.confidence,
                    candidate.last_used_at,
                    candidate.status.value,
                    candidate.revision,
                    memory_id,
                    expected_revision,
                    _SQLITE_INTEGER_MAX,
                    *scope_params,
                ),
            )
        if cursor.rowcount != 1:
            raise PersistenceConflictError("memory revision conflict")
        return self.load_memory(memory_id, workspace_id)

    def search_memories(
        self, query: str, workspace_id: str | None, limit: int
    ) -> list[MemoryRecord]:
        return [
            record
            for record, _score in self.search_memory_matches(query, workspace_id, limit)
        ]

    def search_memory_matches(
        self, query: str, workspace_id: str | None, limit: int
    ) -> list[tuple[MemoryRecord, float]]:
        fts_query = _fts_query(query)
        if workspace_id is not None:
            validate_identifier(workspace_id)
            scope_sql = "and (memory_records.workspace_id = ? or memory_records.scope = 'user_global')"
            scope_params: tuple[object, ...] = (workspace_id,)
        else:
            scope_sql = "and memory_records.scope = 'user_global'"
            scope_params = ()
        if type(limit) is not int or not 0 < limit <= 100:
            raise ValueError("invalid memory search limit")
        connection = self.database.connection()
        try:
            rows = connection.execute(
                "select memory_records.* from memory_records_fts "
                "join memory_records on memory_records.rowid = memory_records_fts.rowid "
                "where memory_records_fts match ? and memory_records.status = 'active' "
                + scope_sql
                + " order by bm25(memory_records_fts), memory_records.updated_at desc, "
                "memory_records.memory_id limit ?",
                (fts_query, *scope_params, limit),
            ).fetchall()
        finally:
            connection.close()
        return [
            (_memory_record(row), 1 / (index + 1))
            for index, row in enumerate(rows)
        ]


def _validate_record(record: MemoryRecord) -> None:
    if not isinstance(record, MemoryRecord):
        raise ValueError("invalid memory record")
    replace(record)
    validate_identifier(record.memory_id)
    validate_identifier(record.source_session)
    validate_identifier(record.source_event)
    validate_identifier(record.subject_key)
    if record.workspace_id is not None:
        validate_identifier(record.workspace_id)
    validate_memory_content(record.content)
    _validate_revision(record.revision)


def _record_values(record: MemoryRecord) -> tuple[object, ...]:
    return (
        record.memory_id,
        record.kind.value,
        record.scope.value,
        record.workspace_id,
        record.source_session,
        record.source_event,
        record.subject_key,
        record.content,
        record.created_at,
        record.updated_at,
        record.importance,
        record.confidence,
        record.last_used_at,
        record.status.value,
        record.revision,
    )


def _memory_record(row) -> MemoryRecord:
    return MemoryRecord(
        row["memory_id"],
        MemoryKind(row["kind"]),
        MemoryScope(row["scope"]),
        row["workspace_id"],
        row["source_session"],
        row["source_event"],
        row["content"],
        row["created_at"],
        row["updated_at"],
        row["importance"],
        row["confidence"],
        row["last_used_at"],
        MemoryStatus(row["status"]),
        row["revision"],
        row["subject_key"],
    )


def _validate_revision(value: object) -> None:
    if type(value) is not int or not 0 <= value <= _SQLITE_INTEGER_MAX:
        raise ValueError("invalid memory revision")


def _scope_filter(workspace_id: str | None) -> tuple[str, tuple[object, ...]]:
    if workspace_id is None:
        return "scope = 'user_global'", ()
    validate_identifier(workspace_id)
    return "(workspace_id = ? or scope = 'user_global')", (workspace_id,)


def _fts_query(query: str) -> str:
    if not isinstance(query, str) or len(query.encode("utf-8")) > 4096:
        raise ValueError("invalid memory search query")
    terms = re.findall(r"\w+", query, re.UNICODE)[:16]
    if not terms:
        raise ValueError("invalid memory search query")
    return " AND ".join(f'"{term[:64]}"' for term in terms)


def _next_updated_at(current: str) -> str:
    current_time = datetime.fromisoformat(current).astimezone(UTC)
    try:
        next_time = current_time + timedelta(microseconds=1)
    except OverflowError as error:
        raise PersistenceConflictError("memory timestamp is at its maximum") from error
    return max(
        datetime.now(UTC), next_time
    ).isoformat()
