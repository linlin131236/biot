from __future__ import annotations

from bolt_core.permission_audit_log import PermissionAuditLog


def test_permission_audit_log_hash_chains_and_redacts_secret_payload():
    audit = PermissionAuditLog()

    first = audit.append(
        runtime_id="hermes",
        subject="server_123.read_file",
        risk="medium",
        decision="approved",
        payload={"path": "README.md", "api_key": "SECRET_CANARY_AUDIT_123"},
    )
    second = audit.append(
        runtime_id="native",
        subject="terminal.spawn",
        risk="high",
        decision="denied",
        payload={"command": "echo safe"},
    )

    assert first.previous_hash == "GENESIS"
    assert second.previous_hash == first.event_hash
    assert first.event_hash != second.event_hash
    assert "SECRET_CANARY_AUDIT_123" not in str(first.to_dict())
    assert first.payload["api_key"] == "[REDACTED]"
