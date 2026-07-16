from __future__ import annotations

from datetime import UTC, datetime, timedelta
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from bolt_core.memory_policy import MemoryPolicyError
from bolt_core.memory_provider import (
    MemoryKind,
    MemoryRecord,
    MemoryScope,
    MemoryStatus,
)
from bolt_core.persistence.database import Database
from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.repositories import ControlPlaneRepository


_CANARY = "SECRET_CANARY_8B7C5A2D"


def _repository(tmp_path):
    return ControlPlaneRepository(Database.open(tmp_path / "user-data"))


def _record(
    memory_id: str,
    *,
    workspace_id: str | None,
    scope: MemoryScope = MemoryScope.WORKSPACE,
    content: str = "项目使用 SQLite FTS5",
) -> MemoryRecord:
    now = datetime.now(UTC).isoformat()
    return MemoryRecord(
        memory_id,
        MemoryKind.PROJECT_FACT,
        scope,
        workspace_id,
        "session_123",
        "event_123",
        content,
        now,
        now,
        0.8,
        0.9,
        None,
        MemoryStatus.ACTIVE,
        0,
    )


def test_memory_migration_creates_records_and_fts_index(tmp_path):
    repository = _repository(tmp_path)

    with closing(repository.database.connection()) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "select name from sqlite_master where type in ('table', 'view')"
            )
        }

    assert {"memory_records", "memory_records_fts"} <= tables


def test_memory_repository_isolates_workspaces_and_includes_user_global(tmp_path):
    repository = _repository(tmp_path)
    workspace_a = repository.save_workspace("C:/Projects/A")
    workspace_b = repository.save_workspace("C:/Projects/B")
    repository.save_memory(_record("memory_a", workspace_id=workspace_a))
    repository.save_memory(_record("memory_b", workspace_id=workspace_b))
    repository.save_memory(
        _record(
            "memory_global",
            workspace_id=None,
            scope=MemoryScope.USER_GLOBAL,
            content="用户偏好中文",
        )
    )

    assert [item.memory_id for item in repository.list_memories(workspace_a)] == [
        "memory_a",
        "memory_global",
    ]
    assert [item.memory_id for item in repository.list_memories(workspace_b)] == [
        "memory_b",
        "memory_global",
    ]
    with pytest.raises(KeyError):
        repository.load_memory("memory_b", workspace_a)
    with pytest.raises(KeyError):
        repository.update_memory(
            "memory_b", workspace_a, 0, {"content": "cross workspace"}
        )
    assert repository.load_memory("memory_global", workspace_a).memory_id == "memory_global"


def test_memory_repository_cas_update_survives_database_reopen(tmp_path):
    data_root = tmp_path / "user-data"
    repository = ControlPlaneRepository(Database.open(data_root))
    workspace_id = repository.save_workspace("C:/Projects/A")
    repository.save_memory(_record("memory_123", workspace_id=workspace_id))

    updated = repository.update_memory(
        "memory_123", workspace_id, 0, {"content": "项目使用统一 SQLite FTS5"}
    )
    with pytest.raises(PersistenceConflictError):
        repository.update_memory(
            "memory_123", workspace_id, 0, {"status": MemoryStatus.DISABLED}
        )

    reopened = ControlPlaneRepository(Database.open(data_root))
    restored = reopened.load_memory("memory_123", workspace_id)
    assert (updated.revision, restored.revision, restored.content) == (
        1,
        1,
        "项目使用统一 SQLite FTS5",
    )


def test_memory_fts_tracks_create_update_and_disabled_status(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")
    repository.save_memory(
        _record("memory_123", workspace_id=workspace_id, content="alpha architecture")
    )
    assert [item.memory_id for item in repository.search_memories("alpha", workspace_id, 5)] == [
        "memory_123"
    ]

    repository.update_memory(
        "memory_123", workspace_id, 0, {"content": "beta architecture"}
    )
    assert repository.search_memories("alpha", workspace_id, 5) == []
    assert [item.memory_id for item in repository.search_memories("beta", workspace_id, 5)] == [
        "memory_123"
    ]
    repository.update_memory(
        "memory_123", workspace_id, 1, {"status": MemoryStatus.DISABLED}
    )
    assert repository.search_memories("beta", workspace_id, 5) == []


def test_memory_search_and_updates_cannot_cross_workspace_or_change_scope(tmp_path):
    repository = _repository(tmp_path)
    workspace_a = repository.save_workspace("C:/Projects/A")
    workspace_b = repository.save_workspace("C:/Projects/B")
    repository.save_memory(
        _record("memory_a", workspace_id=workspace_a, content="alpha shared term")
    )
    repository.save_memory(
        _record("memory_b", workspace_id=workspace_b, content="beta shared term")
    )

    assert [item.memory_id for item in repository.search_memories("shared", workspace_a, 5)] == [
        "memory_a"
    ]
    with pytest.raises(ValueError):
        repository.update_memory(
            "memory_a", workspace_a, 0, {"scope": MemoryScope.USER_GLOBAL}
        )


def test_memory_cas_allows_only_one_concurrent_writer_and_rejects_max_revision(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")
    repository.save_memory(_record("memory_123", workspace_id=workspace_id))

    def update(content):
        try:
            return repository.update_memory(
                "memory_123", workspace_id, 0, {"content": content}
            ).revision
        except PersistenceConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(update, ["first writer", "second writer"]))
    assert sorted(results, key=str) == [1, "conflict"]

    with repository.database.transaction() as connection:
        connection.execute(
            "update memory_records set revision = ? where memory_id = ?",
            (2**63 - 1, "memory_123"),
        )
    with pytest.raises(PersistenceConflictError):
        repository.update_memory(
            "memory_123", workspace_id, 2**63 - 1, {"content": "overflow"}
        )


def test_rejected_memory_secret_never_reaches_sqlite_or_backup(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")

    with pytest.raises(MemoryPolicyError):
        repository.save_memory(
            _record(
                "memory_secret",
                workspace_id=workspace_id,
                content=f"password={_CANARY}",
            )
        )
    repository.database.create_backup("memory-secret-rejected")

    paths = [
        repository.database.path,
        repository.database.path.with_name(repository.database.path.name + "-wal"),
        repository.database.path.with_name(repository.database.path.name + "-shm"),
        *(repository.database.path.parent / "backups").glob("*.sqlite3"),
    ]
    assert [path.name for path in paths if path.exists() and _CANARY.encode() in path.read_bytes()] == []


def test_memory_create_requires_revision_zero_and_search_query_is_bounded(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")

    with pytest.raises(ValueError):
        repository.save_memory(
            replace(_record("memory_123", workspace_id=workspace_id), revision=1)
        )
    with pytest.raises(ValueError):
        repository.search_memories("A" * 4097, workspace_id, 5)
    with pytest.raises(ValueError):
        repository.search_memories("()", workspace_id, 5)


def test_memory_update_never_moves_updated_at_backwards(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    repository.save_memory(
        replace(_record("memory_123", workspace_id=workspace_id), updated_at=future)
    )

    updated = repository.update_memory(
        "memory_123", workspace_id, 0, {"content": "monotonic update"}
    )

    assert datetime.fromisoformat(updated.updated_at) >= datetime.fromisoformat(future)


def test_memory_timestamps_are_normalized_to_utc_before_text_sorting(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")
    older = replace(
        _record("memory_older", workspace_id=workspace_id),
        created_at="2026-01-01T10:00:00+08:00",
        updated_at="2026-01-01T10:00:00+08:00",
    )
    newer = replace(
        _record("memory_newer", workspace_id=workspace_id),
        created_at="2026-01-01T03:00:00+00:00",
        updated_at="2026-01-01T03:00:00+00:00",
    )
    repository.save_memory(older)
    repository.save_memory(newer)

    records = repository.list_memories(workspace_id)

    assert [record.memory_id for record in records] == ["memory_older", "memory_newer"]
    assert records[0].created_at == "2026-01-01T02:00:00+00:00"


def test_memory_list_is_bounded_and_global_update_uses_visible_scope(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")
    repository.save_memory(
        _record(
            "memory_global",
            workspace_id=None,
            scope=MemoryScope.USER_GLOBAL,
            content="global preference",
        )
    )

    updated = repository.update_memory(
        "memory_global", workspace_id, 0, {"content": "updated global preference"}
    )

    assert updated.content == "updated global preference"
    with pytest.raises(ValueError):
        repository.list_memories(workspace_id, limit=True)
    with pytest.raises(ValueError):
        repository.list_memories(workspace_id, limit=101)


def test_memory_update_reports_timestamp_ceiling_without_partial_write(tmp_path):
    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")
    ceiling = "9999-12-31T23:59:59.999999+00:00"
    repository.save_memory(
        replace(_record("memory_123", workspace_id=workspace_id), updated_at=ceiling)
    )

    with pytest.raises(PersistenceConflictError, match="timestamp"):
        repository.update_memory(
            "memory_123", workspace_id, 0, {"content": "must not write"}
        )

    restored = repository.load_memory("memory_123", workspace_id)
    assert restored.revision == 0
    assert restored.content == "项目使用 SQLite FTS5"
