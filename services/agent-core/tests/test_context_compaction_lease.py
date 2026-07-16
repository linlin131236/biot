import pytest

from bolt_core.persistence.database import Database
from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.repositories import ControlPlaneRepository


def _repository(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/Lease")
    repository.create_runtime_task(
        "task_session_123", workspace_id, "session_123", "bolt-native", "external_123", {}
    )
    return repository


def test_compaction_lease_is_exclusive_and_survives_repository_restart(tmp_path):
    repository = _repository(tmp_path)

    lease = repository.acquire_context_lease("session_123", "owner_a", 1_000, 500)

    assert lease == {
        "session_id": "session_123",
        "owner_id": "owner_a",
        "expires_at_ms": 1_500,
        "revision": 0,
    }
    restarted = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    with pytest.raises(PersistenceConflictError):
        restarted.acquire_context_lease("session_123", "owner_b", 1_499, 500)


def test_expired_lease_can_be_taken_over_and_stale_owner_cannot_release(tmp_path):
    repository = _repository(tmp_path)
    first = repository.acquire_context_lease("session_123", "owner_a", 1_000, 500)

    second = repository.acquire_context_lease("session_123", "owner_b", 1_500, 250)

    assert second["owner_id"] == "owner_b"
    assert second["revision"] == first["revision"] + 1
    with pytest.raises(PersistenceConflictError):
        repository.release_context_lease(
            "session_123", "owner_a", first["revision"]
        )
    repository.release_context_lease("session_123", "owner_b", second["revision"])
    third = repository.acquire_context_lease("session_123", "owner_c", 1_600, 100)
    assert third["owner_id"] == "owner_c"


@pytest.mark.parametrize(
    ("now_ms", "ttl_ms"),
    [(-1, 1), (0, 0), (0, -1), (2**63 - 1, 1), (True, 1)],
)
def test_compaction_lease_rejects_invalid_time_without_writing(tmp_path, now_ms, ttl_ms):
    repository = _repository(tmp_path)

    with pytest.raises(ValueError):
        repository.acquire_context_lease("session_123", "owner_a", now_ms, ttl_ms)

    connection = repository.database.connection()
    try:
        assert connection.execute(
            "select count(*) from context_compaction_leases"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_compaction_lease_never_grants_an_unreleasable_max_revision(tmp_path):
    repository = _repository(tmp_path)
    lease = repository.acquire_context_lease("session_123", "owner_a", 1_000, 1)
    connection = repository.database.connection()
    try:
        connection.execute(
            "update context_compaction_leases set expires_at_ms = 0, revision = ? "
            "where session_id = ?",
            (2**63 - 2, lease["session_id"]),
        )
    finally:
        connection.close()

    with pytest.raises(PersistenceConflictError):
        repository.acquire_context_lease("session_123", "owner_b", 2_000, 100)


def test_compaction_lease_uses_the_real_runtime_session_identity(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/RuntimeLease")
    repository.create_runtime_task(
        "task_run_123", workspace_id, "run_123", "bolt-native", "external_123", {}
    )

    lease = repository.acquire_context_lease("run_123", "owner_a", 1_000, 500)

    assert lease["session_id"] == "run_123"
