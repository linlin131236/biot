import sqlite3

import pytest

from bolt_core.persistence.database import Database
from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.repositories import ControlPlaneRepository


def _repository(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/Snapshot")
    repository.create_runtime_task(
        "task_session_123", workspace_id, "session_123", "bolt-native", "external_123", {}
    )
    return repository


def _commit(repository, lease, expected_revision, payload, now_ms=1_100):
    return repository.commit_context_snapshot(
        "session_123",
        lease["owner_id"],
        lease["revision"],
        now_ms,
        expected_revision,
        payload,
    )


def test_snapshot_commit_is_durable_and_retains_older_revisions(tmp_path):
    repository = _repository(tmp_path)
    first_lease = repository.acquire_context_lease("session_123", "owner_a", 1_000, 500)
    first = _commit(repository, first_lease, None, {"summary": "first"})

    second_lease = repository.acquire_context_lease("session_123", "owner_b", 1_200, 500)
    second = _commit(repository, second_lease, 0, {"summary": "second"}, 1_300)

    assert first["revision"] == 0
    assert second["revision"] == 1
    assert repository.list_context_snapshots("session_123") == [first, second]
    restarted = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    assert restarted.load_active_context_snapshot("session_123") == second


def test_snapshot_commit_rolls_back_new_row_when_head_switch_fails(tmp_path):
    repository = _repository(tmp_path)
    first_lease = repository.acquire_context_lease("session_123", "owner_a", 1_000, 500)
    first = _commit(repository, first_lease, None, {"summary": "stable"})
    second_lease = repository.acquire_context_lease("session_123", "owner_b", 1_200, 500)
    connection = repository.database.connection()
    try:
        connection.execute(
            "create trigger reject_context_head before update on context_snapshot_heads "
            "begin select raise(abort, 'head rejected'); end"
        )
    finally:
        connection.close()

    with pytest.raises(sqlite3.IntegrityError, match="head rejected"):
        _commit(repository, second_lease, 0, {"summary": "must rollback"}, 1_300)

    assert repository.load_active_context_snapshot("session_123") == first
    assert repository.list_context_snapshots("session_123") == [first]


@pytest.mark.parametrize(
    ("owner_id", "now_ms", "expected_revision"),
    [("owner_b", 1_050, None), ("owner_a", 1_100, None), ("owner_a", 1_050, 0)],
    ids=["wrong-owner", "expired", "wrong-active-revision"],
)
def test_snapshot_commit_rejects_invalid_authority_without_writing(
    tmp_path, owner_id, now_ms, expected_revision
):
    repository = _repository(tmp_path)
    lease = repository.acquire_context_lease("session_123", "owner_a", 1_000, 100)

    with pytest.raises(PersistenceConflictError):
        repository.commit_context_snapshot(
            "session_123", owner_id, lease["revision"], now_ms,
            expected_revision, {"summary": "rejected"},
        )

    with pytest.raises(KeyError):
        repository.load_active_context_snapshot("session_123")


def test_snapshot_secret_is_rejected_before_database_write(tmp_path):
    repository = _repository(tmp_path)
    lease = repository.acquire_context_lease("session_123", "owner_a", 1_000, 500)

    with pytest.raises(ValueError):
        _commit(repository, lease, None, {"summary": "apiKey=C4N4RY7D83CBB5XX"})

    backup = repository.database.create_backup("after-context-secret")
    assert b"C4N4RY7D83CBB5XX" not in repository.database.path.read_bytes()
    assert b"C4N4RY7D83CBB5XX" not in backup.read_bytes()
