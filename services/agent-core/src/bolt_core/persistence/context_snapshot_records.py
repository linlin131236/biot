"""Atomic revisioned context snapshots guarded by a session lease."""

import json

from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.models import validate_identifier, validate_json_object

_SQLITE_INTEGER_MAX = 2**63 - 1


def _revision(value: object, *, optional: bool = False) -> int | None:
    if optional and value is None:
        return None
    if type(value) is not int or not 0 <= value <= _SQLITE_INTEGER_MAX:
        raise ValueError("invalid snapshot revision")
    return value


class ContextSnapshotRecordsMixin:
    def commit_context_snapshot(
        self,
        session_id: str,
        owner_id: str,
        lease_revision: int,
        now_ms: int,
        expected_active_revision: int | None,
        payload: dict,
    ) -> dict:
        validate_identifier(session_id)
        validate_identifier(owner_id)
        lease_version = _revision(lease_revision)
        now = _revision(now_ms)
        expected = _revision(expected_active_revision, optional=True)
        serialized = validate_json_object(payload)
        with self.database.transaction() as connection:
            lease = connection.execute(
                "select owner_id, expires_at_ms, revision from context_compaction_leases "
                "where session_id = ?", (session_id,),
            ).fetchone()
            if (
                lease is None
                or lease["owner_id"] != owner_id
                or lease["revision"] != lease_version
                or lease["expires_at_ms"] <= now
                or lease_version == _SQLITE_INTEGER_MAX
            ):
                raise PersistenceConflictError("context compaction lease conflict")
            head = connection.execute(
                "select active_revision from context_snapshot_heads where session_id = ?",
                (session_id,),
            ).fetchone()
            active = None if head is None else head["active_revision"]
            if active != expected or active == _SQLITE_INTEGER_MAX:
                raise PersistenceConflictError("context snapshot revision conflict")
            next_revision = 0 if active is None else active + 1
            connection.execute(
                "insert into context_snapshots"
                "(session_id, revision, payload_json, created_at_ms) values (?, ?, ?, ?)",
                (session_id, next_revision, serialized, now),
            )
            if active is None:
                connection.execute(
                    "insert into context_snapshot_heads"
                    "(session_id, active_revision, updated_at_ms) values (?, ?, ?)",
                    (session_id, next_revision, now),
                )
            else:
                cursor = connection.execute(
                    "update context_snapshot_heads set active_revision = ?, updated_at_ms = ? "
                    "where session_id = ? and active_revision = ?",
                    (next_revision, now, session_id, active),
                )
                if cursor.rowcount != 1:
                    raise PersistenceConflictError("context snapshot revision conflict")
            cursor = connection.execute(
                "update context_compaction_leases set expires_at_ms = 0, "
                "revision = revision + 1 where session_id = ? and owner_id = ? "
                "and revision = ? and revision < ?",
                (session_id, owner_id, lease_version, _SQLITE_INTEGER_MAX),
            )
            if cursor.rowcount != 1:
                raise PersistenceConflictError("context compaction lease conflict")
        return {
            "session_id": session_id,
            "revision": next_revision,
            "payload": json.loads(serialized),
            "created_at_ms": now,
        }

    def load_active_context_snapshot(self, session_id: str) -> dict:
        validate_identifier(session_id)
        connection = self.database.connection()
        try:
            row = connection.execute(
                "select s.session_id, s.revision, s.payload_json, s.created_at_ms "
                "from context_snapshot_heads h join context_snapshots s "
                "on s.session_id = h.session_id and s.revision = h.active_revision "
                "where h.session_id = ?", (session_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise KeyError(session_id)
        return _snapshot(row)

    def list_context_snapshots(self, session_id: str) -> list[dict]:
        validate_identifier(session_id)
        connection = self.database.connection()
        try:
            rows = connection.execute(
                "select session_id, revision, payload_json, created_at_ms "
                "from context_snapshots where session_id = ? order by revision",
                (session_id,),
            ).fetchall()
        finally:
            connection.close()
        return [_snapshot(row) for row in rows]


def _snapshot(row) -> dict:
    record = dict(row)
    record["payload"] = json.loads(record.pop("payload_json"))
    return record
