"""Append-only permission audit events with hash chaining and redaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
from typing import Any

from bolt_core.evidence_redactor import redact

_SENSITIVE_KEY_PARTS = ("apikey", "authorization", "password", "privatekey", "secret", "token", "cookie")


@dataclass(frozen=True)
class PermissionAuditEvent:
    sequence: int
    runtime_id: str
    subject: str
    risk: str
    decision: str
    payload: dict
    previous_hash: str
    event_hash: str
    created_at: str

    def to_dict(self) -> dict:
        return {
            "sequence": self.sequence,
            "runtime_id": self.runtime_id,
            "subject": self.subject,
            "risk": self.risk,
            "decision": self.decision,
            "payload": self.payload,
            "previous_hash": self.previous_hash,
            "event_hash": self.event_hash,
            "created_at": self.created_at,
        }


class PermissionAuditLog:
    def __init__(self) -> None:
        self._events: list[PermissionAuditEvent] = []

    def append(
        self, *, runtime_id: str, subject: str, risk: str, decision: str, payload: dict,
    ) -> PermissionAuditEvent:
        safe_payload = _redact_payload(payload)
        previous_hash = self._events[-1].event_hash if self._events else "GENESIS"
        created_at = datetime.now(UTC).isoformat()
        sequence = len(self._events) + 1
        event_hash = _hash_event(
            sequence, runtime_id, subject, risk, decision, safe_payload, previous_hash, created_at,
        )
        event = PermissionAuditEvent(
            sequence, runtime_id, subject, risk, decision, safe_payload,
            previous_hash, event_hash, created_at,
        )
        self._events.append(event)
        return event

    def events(self) -> list[PermissionAuditEvent]:
        return list(self._events)


def _hash_event(
    sequence: int, runtime_id: str, subject: str, risk: str, decision: str,
    payload: dict, previous_hash: str, created_at: str,
) -> str:
    body = json.dumps(
        {
            "sequence": sequence,
            "runtime_id": runtime_id,
            "subject": subject,
            "risk": risk,
            "decision": decision,
            "payload": payload,
            "previous_hash": previous_hash,
            "created_at": created_at,
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _redact_payload(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, nested in value.items():
            if _is_sensitive_key(str(key)):
                result[key] = "[REDACTED]"
            else:
                result[key] = _redact_payload(nested)
        return result
    if isinstance(value, list):
        return [_redact_payload(item) for item in value]
    if isinstance(value, str):
        return redact(value)
    return value


def _is_sensitive_key(key: str) -> bool:
    normalized = "".join(character for character in key.casefold() if character.isalnum())
    return any(part in normalized for part in _SENSITIVE_KEY_PARTS)
