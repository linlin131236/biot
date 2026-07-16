from __future__ import annotations

from datetime import UTC, datetime
from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

from bolt_core.memory_candidate import (
    MemoryAdmissionStatus,
    MemoryCandidate,
    MemoryEvidence,
)
from bolt_core.memory_provider import MemoryKind, MemoryScope, MemoryStatus
from bolt_core.persistence.database import Database
from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.repositories import ControlPlaneRepository


def _candidate(workspace_id: str, content: str) -> MemoryCandidate:
    return MemoryCandidate(
        MemoryKind.PROJECT_FACT,
        MemoryScope.WORKSPACE,
        workspace_id,
        "session_123",
        "event_123",
        "project_database",
        content,
        0.8,
        0.9,
        MemoryEvidence.VERIFIED_TEST,
        1,
    )


def _writer(repository, *memory_ids):
    from bolt_core.memory_writer import MemoryWriter

    ids = iter(memory_ids)
    ticks = iter(
        [
            datetime(2026, 7, 16, 1, 0, tzinfo=UTC),
            datetime(2026, 7, 16, 1, 1, tzinfo=UTC),
            datetime(2026, 7, 16, 1, 2, tzinfo=UTC),
        ]
    )
    return MemoryWriter(
        repository,
        memory_id_factory=lambda: next(ids),
        clock=lambda: next(ticks),
    )


def test_writer_accepts_candidate_and_deduplicates_after_database_reopen(tmp_path):
    data_root = tmp_path / "user-data"
    repository = ControlPlaneRepository(Database.open(data_root))
    workspace_id = repository.save_workspace("C:/Projects/A")
    candidate = _candidate(workspace_id, "项目数据库是 SQLite")

    accepted = _writer(repository, "memory_accepted").write(candidate)

    assert accepted.status is MemoryAdmissionStatus.ACCEPTED
    assert accepted.memory_id == "memory_accepted"
    stored = repository.load_memory("memory_accepted", workspace_id)
    assert stored.subject_key == "project_database"
    assert stored.status is MemoryStatus.ACTIVE

    reopened = ControlPlaneRepository(Database.open(data_root))
    duplicate = _writer(reopened, "memory_unused").write(candidate)

    assert duplicate.status is MemoryAdmissionStatus.DUPLICATE
    assert duplicate.related_memory_ids == ("memory_accepted",)
    assert [item.memory_id for item in reopened.list_memories(workspace_id)] == [
        "memory_accepted"
    ]


def test_writer_requires_confirmation_before_superseding_conflicting_memory(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/A")
    writer = _writer(repository, "memory_old", "memory_new")
    old = writer.write(_candidate(workspace_id, "项目数据库是 SQLite"))
    conflicting = _candidate(workspace_id, "项目数据库是 PostgreSQL")

    pending = writer.write(conflicting)

    assert pending.status is MemoryAdmissionStatus.NEEDS_CONFIRMATION
    assert pending.related_memory_ids == (old.memory_id,)
    assert repository.load_memory(old.memory_id, workspace_id).status is MemoryStatus.ACTIVE
    assert len(repository.list_memories(workspace_id)) == 1

    replaced = writer.write(conflicting, confirmed_related_ids=(old.memory_id,))

    assert replaced.status is MemoryAdmissionStatus.ACCEPTED
    assert replaced.memory_id == "memory_new"
    superseded = repository.load_memory(old.memory_id, workspace_id)
    assert superseded.status is MemoryStatus.SUPERSEDED
    assert superseded.revision == 1
    assert repository.load_memory("memory_new", workspace_id).status is MemoryStatus.ACTIVE


def test_writer_rejects_stale_or_partial_conflict_confirmation(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/A")
    writer = _writer(repository, "memory_old", "memory_unused")
    old = writer.write(_candidate(workspace_id, "项目数据库是 SQLite"))

    result = writer.write(
        _candidate(workspace_id, "项目数据库是 PostgreSQL"),
        confirmed_related_ids=("memory_stale",),
    )

    assert result.status is MemoryAdmissionStatus.NEEDS_CONFIRMATION
    assert result.related_memory_ids == (old.memory_id,)
    assert repository.load_memory(old.memory_id, workspace_id).status is MemoryStatus.ACTIVE
    assert len(repository.list_memories(workspace_id)) == 1


def test_writer_keeps_global_and_workspace_subjects_independent(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/A")
    workspace_candidate = _candidate(workspace_id, "项目数据库是 SQLite")
    global_candidate = MemoryCandidate(
        MemoryKind.PROJECT_FACT,
        MemoryScope.USER_GLOBAL,
        None,
        "session_123",
        "event_global",
        "project_database",
        "用户默认数据库是 SQLite",
        0.8,
        0.9,
        MemoryEvidence.VERIFIED_TEST,
        1,
    )
    writer = _writer(repository, "memory_workspace", "memory_global")

    assert writer.write(workspace_candidate).status is MemoryAdmissionStatus.ACCEPTED
    assert writer.write(global_candidate).status is MemoryAdmissionStatus.ACCEPTED
    assert {item.memory_id for item in repository.list_memories(workspace_id)} == {
        "memory_workspace",
        "memory_global",
    }


def test_writer_concurrent_duplicate_creates_only_one_active_memory(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/A")
    candidate = _candidate(workspace_id, "项目数据库是 SQLite")

    def write(memory_id):
        return _writer(repository, memory_id).write(candidate)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, ("memory_a", "memory_b")))

    assert sorted(result.status.value for result in results) == ["accepted", "duplicate"]
    active = repository.list_memory_subject(
        candidate.kind, candidate.scope, workspace_id, candidate.subject_key
    )
    assert len(active) == 1


def test_writer_rolls_back_supersede_when_new_insert_fails(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/A")
    first = _writer(repository, "memory_same").write(
        _candidate(workspace_id, "项目数据库是 SQLite")
    )

    with pytest.raises(sqlite3.IntegrityError):
        _writer(repository, "memory_same").write(
            _candidate(workspace_id, "项目数据库是 PostgreSQL"),
            confirmed_related_ids=(first.memory_id,),
        )

    original = repository.load_memory("memory_same", workspace_id)
    assert original.status is MemoryStatus.ACTIVE
    assert original.revision == 0


def test_writer_invalidates_confirmation_when_subject_revision_changes(
    tmp_path, monkeypatch
):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/A")
    old = _writer(repository, "memory_old").write(
        _candidate(workspace_id, "项目数据库是 SQLite")
    )
    original_replace = repository.replace_memory_subject
    injected = False

    def mutate_before_replace(record, expected):
        nonlocal injected
        if not injected:
            injected = True
            repository.update_memory(
                old.memory_id,
                workspace_id,
                0,
                {"content": "项目数据库是 MySQL"},
            )
        return original_replace(record, expected)

    monkeypatch.setattr(repository, "replace_memory_subject", mutate_before_replace)

    result = _writer(repository, "memory_new").write(
        _candidate(workspace_id, "项目数据库是 PostgreSQL"),
        confirmed_related_ids=(old.memory_id,),
    )

    assert result.status is MemoryAdmissionStatus.NEEDS_CONFIRMATION
    current = repository.load_memory(old.memory_id, workspace_id)
    assert current.content == "项目数据库是 MySQL"
    assert current.status is MemoryStatus.ACTIVE
    assert current.revision == 1
    assert [item.memory_id for item in repository.list_memories(workspace_id)] == [
        old.memory_id
    ]


def test_writer_rejected_candidate_never_reaches_repository(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/A")
    candidate = MemoryCandidate(
        MemoryKind.PROJECT_FACT,
        MemoryScope.WORKSPACE,
        workspace_id,
        "session_123",
        "event_123",
        "project_database",
        "未经验证的猜测",
        0.8,
        0.9,
        MemoryEvidence.MODEL_GUESS,
        1,
    )

    result = _writer(repository, "memory_unused").write(candidate)

    assert result.status is MemoryAdmissionStatus.REJECTED
    assert repository.list_memories(workspace_id) == []


def test_writer_does_not_retry_permanent_persistence_conflict(tmp_path, monkeypatch):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/A")
    calls = 0

    def permanent_conflict(_record, _expected):
        nonlocal calls
        calls += 1
        raise PersistenceConflictError("memory revision conflict")

    monkeypatch.setattr(repository, "replace_memory_subject", permanent_conflict)

    with pytest.raises(PersistenceConflictError, match="revision"):
        _writer(repository, "memory_new").write(
            _candidate(workspace_id, "项目数据库是 SQLite")
        )

    assert calls == 1
    assert repository.list_memories(workspace_id) == []
