from __future__ import annotations

import json
import sys
import time

from bolt_core.harness import Harness
from bolt_core.permission_audit_log import PermissionAuditLog
from bolt_core.tool_protocol import ToolRequest


def test_harness_records_permission_decision_in_audit_log_and_redacts_payload(tmp_path):
    audit = PermissionAuditLog()
    harness = Harness(str(tmp_path), permission_audit_log=audit)
    run = harness.create_run("audit permissions")

    request = ToolRequest.create(
        "terminal.spawn",
        "spawn",
        {"command": "echo token=SECRET_CANARY_PERMISSION_AUDIT_123"},
    )
    harness.submit_tool_request(run.id, request)

    events = audit.events()
    assert len(events) == 1
    event = events[0]
    assert event.runtime_id == run.id
    assert event.subject == "terminal.spawn.spawn"
    assert event.decision in {"allowed", "pending_permission", "denied"}
    assert event.previous_hash == "GENESIS"
    assert "SECRET_CANARY_PERMISSION_AUDIT_123" not in str(event.to_dict())
    assert "[已脱敏]" in str(event.to_dict()) or "[REDACTED]" in str(event.to_dict())



def test_harness_records_approval_result_in_permission_audit_log(tmp_path):
    audit = PermissionAuditLog()
    harness = Harness(str(tmp_path), permission_audit_log=audit)
    run = harness.create_run("audit approvals")
    target = tmp_path / "file.txt"
    target.write_text("old\n", encoding="utf-8")

    request = ToolRequest.create(
        "file.write",
        "write",
        {"path": "file.txt", "proposed_content": "new\n"},
    )
    pending = harness.submit_tool_request(run.id, request)
    harness.approve_permission(pending.request_id)

    events = audit.events()
    assert len(events) == 2
    assert events[1].previous_hash == events[0].event_hash
    assert events[1].subject == "file.write.write"
    assert events[1].decision == "approved"
    assert events[1].payload["request_id"] == pending.request_id


def test_harness_records_terminal_user_actions_in_permission_audit_log(tmp_path):
    audit = PermissionAuditLog()
    harness = Harness(str(tmp_path), permission_audit_log=audit)
    run = harness.create_run("audit terminal runtime actions")
    command = f'"{sys.executable}" -u -c "import sys; print(sys.stdin.readline().strip())"'
    request = ToolRequest.create("terminal.spawn", "spawn", {"command": command})
    harness.submit_tool_request(run.id, request)
    approved = harness.approve_permission(request.id)
    session_id = json.loads(approved.output or "{}")["session_id"]

    harness.terminal_resize(session_id, 90, 30, run.id)
    harness.terminal_stdin(session_id, "token=SECRET_CANARY_TERMINAL_AUDIT\n", run.id)
    deadline = time.monotonic() + 5
    poll = harness.terminal_poll(session_id, run.id)
    while poll["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        poll = harness.terminal_poll(session_id, run.id)
    harness.terminal_output(session_id, run.id, 0, 10)
    kill_request = ToolRequest.create(
        "terminal.spawn",
        "spawn",
        {"command": f'"{sys.executable}" -c "import time; time.sleep(5)"'},
    )
    harness.submit_tool_request(run.id, kill_request)
    kill_session = json.loads(harness.approve_permission(kill_request.id).output or "{}")["session_id"]
    harness.terminal_kill(kill_session, run.id)

    subjects = [event.subject for event in audit.events()]
    assert "terminal.resize.resize" in subjects
    assert "terminal.stdin.write" in subjects
    assert "terminal.poll.poll" in subjects
    assert "terminal.output.read" in subjects
    assert "terminal.kill.kill" in subjects
    assert "SECRET_CANARY_TERMINAL_AUDIT" not in str([event.to_dict() for event in audit.events()])
