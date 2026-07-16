"""Transactional leases for one context compactor per session."""

from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.models import validate_identifier

_SQLITE_INTEGER_MAX = 2**63 - 1


def _validate_time(value: object, *, positive: bool = False) -> int:
    if type(value) is not int or value < (1 if positive else 0) or value > _SQLITE_INTEGER_MAX:
        raise ValueError("invalid lease time")
    return value


class ContextLeaseRecordsMixin:
    def acquire_context_lease(
        self, session_id: str, owner_id: str, now_ms: int, ttl_ms: int,
    ) -> dict:
        validate_identifier(session_id)
        validate_identifier(owner_id)
        now = _validate_time(now_ms)
        ttl = _validate_time(ttl_ms, positive=True)
        if now > _SQLITE_INTEGER_MAX - ttl:
            raise ValueError("lease expiry exceeds SQLite integer range")
        expires_at = now + ttl
        with self.database.transaction() as connection:
            if connection.execute(
                "select 1 from runtime_sessions where id = ?", (session_id,)
            ).fetchone() is None:
                raise KeyError(session_id)
            row = connection.execute(
                "select owner_id, expires_at_ms, revision "
                "from context_compaction_leases where session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                revision = 0
                connection.execute(
                    "insert into context_compaction_leases"
                    "(session_id, owner_id, expires_at_ms, revision) values (?, ?, ?, ?)",
                    (session_id, owner_id, expires_at, revision),
                )
            else:
                if row["expires_at_ms"] > now or row["revision"] >= _SQLITE_INTEGER_MAX - 1:
                    raise PersistenceConflictError("context compaction lease conflict")
                revision = row["revision"] + 1
                connection.execute(
                    "update context_compaction_leases set owner_id = ?, expires_at_ms = ?, "
                    "revision = ? where session_id = ? and revision = ?",
                    (owner_id, expires_at, revision, session_id, row["revision"]),
                )
        return {
            "session_id": session_id,
            "owner_id": owner_id,
            "expires_at_ms": expires_at,
            "revision": revision,
        }

    def release_context_lease(
        self, session_id: str, owner_id: str, expected_revision: int,
    ) -> None:
        validate_identifier(session_id)
        validate_identifier(owner_id)
        revision = _validate_time(expected_revision)
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "update context_compaction_leases set expires_at_ms = 0, "
                "revision = revision + 1 where session_id = ? and owner_id = ? "
                "and revision = ? and revision < ?",
                (session_id, owner_id, revision, _SQLITE_INTEGER_MAX),
            )
        if cursor.rowcount != 1:
            raise PersistenceConflictError("context compaction lease conflict")
