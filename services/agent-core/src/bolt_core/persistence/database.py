"""Trusted SQLite database lifecycle for non-sensitive Bolt state."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from enum import Enum
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import uuid4

from bolt_core.persistence.migrations import MigrationError, apply_migrations, needs_migration
from bolt_core.persistence.models import validate_backup_reason


class PersistenceState(str, Enum):
    READY = "ready"
    CORRUPT = "corrupt"
    READ_ONLY_RECOVERY = "read_only_recovery"
    FUTURE_VERSION = "future_version"
    MIGRATION_FAILED = "migration_failed"


def _sqlite_path(path: Path) -> str:
    value = os.fspath(path)
    if os.name != "nt" or len(value) < 240 or value.startswith("\\\\?\\"):
        return value
    if value.startswith("\\\\"):
        return "\\\\?\\UNC\\" + value[2:]
    return "\\\\?\\" + value


class Database:
    def __init__(self, path: Path, state: PersistenceState) -> None:
        self.path = path
        self.state = state

    @classmethod
    def open(cls, data_root: Path) -> "Database":
        path = Path(data_root).resolve() / "state" / "bolt.sqlite3"
        os.makedirs(_sqlite_path(path.parent), exist_ok=True)
        database = cls(path, PersistenceState.READY)
        try:
            connection = database.connection()
            try:
                if database.quick_check(connection) != "ok":
                    database.state = PersistenceState.CORRUPT
                    return database
                if needs_migration(connection):
                    database.create_backup("before-migration")
                with database.transaction(connection):
                    apply_migrations(connection)
            finally:
                connection.close()
        except MigrationError as error:
            database.state = (
                PersistenceState.FUTURE_VERSION
                if "newer" in str(error)
                else PersistenceState.MIGRATION_FAILED
            )
        except RuntimeError:
            database.state = PersistenceState.MIGRATION_FAILED
        except sqlite3.DatabaseError:
            database.state = PersistenceState.CORRUPT
        return database

    def connection(self) -> sqlite3.Connection:
        if self.state is not PersistenceState.READY:
            raise RuntimeError("database is in read-only recovery")
        connection = sqlite3.connect(_sqlite_path(self.path), isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("pragma foreign_keys = on")
            connection.execute("pragma journal_mode = wal")
            connection.execute("pragma busy_timeout = 5000")
            return connection
        except BaseException:
            connection.close()
            raise

    @contextmanager
    def transaction(self, connection: sqlite3.Connection | None = None) -> Iterator[sqlite3.Connection]:
        if self.state is not PersistenceState.READY:
            raise RuntimeError("database is in read-only recovery")
        owned = connection is None
        active = connection or self.connection()
        started = False
        try:
            active.execute("begin immediate")
            started = True
            yield active
            active.execute("commit")
        except BaseException:
            if started and active.in_transaction:
                try:
                    active.execute("rollback")
                except sqlite3.DatabaseError:
                    pass
            raise
        finally:
            if owned:
                active.close()

    def create_backup(self, reason: str) -> Path:
        if self.state is not PersistenceState.READY:
            raise RuntimeError("database is in read-only recovery")
        safe_reason = validate_backup_reason(reason)
        backups = self.path.parent / "backups"
        os.makedirs(_sqlite_path(backups), exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        target = backups / f"bolt-{safe_reason}-{stamp}-{uuid4().hex}.sqlite3"
        if os.name == "nt" and len(str(target)) >= 240:
            reason_tag = sha256(safe_reason.encode("utf-8")).hexdigest()[:12]
            target = backups / f"b-{reason_tag}-{stamp}-{uuid4().hex[:16]}.sqlite3"
        source = self.connection()
        destination = None
        try:
            destination = sqlite3.connect(_sqlite_path(target))
            source.backup(destination)
        finally:
            if destination is not None:
                destination.close()
            source.close()
        if self.quick_check(target) != "ok":
            try:
                os.unlink(_sqlite_path(target))
            except FileNotFoundError:
                pass
            raise RuntimeError("backup integrity check failed")
        return Path(_sqlite_path(target))

    def quick_check(self, connection_or_path: sqlite3.Connection | Path) -> str:
        if isinstance(connection_or_path, sqlite3.Connection):
            return str(connection_or_path.execute("pragma quick_check").fetchone()[0])
        connection = sqlite3.connect(_sqlite_path(connection_or_path))
        try:
            return str(connection.execute("pragma quick_check").fetchone()[0])
        finally:
            connection.close()

    def integrity_check(self) -> str:
        connection = self.connection()
        try:
            return str(connection.execute("pragma integrity_check").fetchone()[0])
        finally:
            connection.close()
