from __future__ import annotations

import time
from pathlib import Path
import sys

from bolt_core.background_executor import BackgroundExecutor, _redact_terminal_text
from bolt_core.terminal_service import TerminalService


def _wait_done(executor: BackgroundExecutor, session_id: str, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    result = executor.poll(session_id)
    while result.status == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        result = executor.poll(session_id)
    return result


def test_terminal_output_redacts_sensitive_assignments(tmp_path: Path):
    executor = BackgroundExecutor(str(tmp_path))

    spawned = executor.spawn("echo api_key=SECRET_CANARY_TERMINAL_123456", str(tmp_path))
    result = _wait_done(executor, spawned.session_id)

    assert result.status == "completed"
    assert "SECRET_CANARY_TERMINAL_123456" not in result.output
    assert "[REDACTED]" in result.output


def test_terminal_output_is_bounded(tmp_path: Path):
    executor = BackgroundExecutor(str(tmp_path), max_output_size=16)

    spawned = executor.spawn("echo 123456789012345678901234567890", str(tmp_path))
    result = _wait_done(executor, spawned.session_id)

    assert result.status == "completed"
    assert "[output truncated]" in result.output


def test_terminal_output_preserves_path_with_token_like_substring(tmp_path: Path):
    path = tmp_path / "disk-green-build" / "workspace"

    assert _redact_terminal_text(str(path)) == str(path)


def test_terminal_completed_session_remains_readable_after_poll(tmp_path: Path):
    executor = BackgroundExecutor(str(tmp_path))

    spawned = executor.spawn("echo terminal-completed-output", str(tmp_path))
    completed = _wait_done(executor, spawned.session_id)
    retained = executor.full_output(spawned.session_id)

    assert completed.status == "completed"
    assert retained.status == "completed"
    assert "terminal-completed-output" in retained.output


def test_terminal_list_does_not_duplicate_a_session_that_finishes_during_poll(tmp_path: Path):
    executor = BackgroundExecutor(str(tmp_path))
    spawned = executor.spawn("echo terminal-list-once", str(tmp_path))

    time.sleep(0.1)
    sessions = executor.list_sessions()

    assert [session.session_id for session in sessions].count(spawned.session_id) == 1


def test_terminal_completed_session_retention_is_bounded(tmp_path: Path):
    executor = BackgroundExecutor(str(tmp_path), max_completed_sessions=2)
    first = executor.spawn("echo first", str(tmp_path))
    second = executor.spawn("echo second", str(tmp_path))
    third = executor.spawn("echo third", str(tmp_path))

    for session in (first, second, third):
        _wait_done(executor, session.session_id)

    sessions = executor.list_sessions()

    assert [session.session_id for session in sessions] == [second.session_id, third.session_id]
    assert executor.full_output(first.session_id).status == "unknown"


def test_terminal_flood_output_reports_structured_truncation(tmp_path: Path):
    service = TerminalService(str(tmp_path))
    service.executor = BackgroundExecutor(str(tmp_path), max_output_size=64)
    command = f'"{sys.executable}" -c "print(\\"x\\" * 4096)"'
    result = service.executor.spawn(command, str(tmp_path), "run_flood")
    deadline = time.monotonic() + 5
    poll = service.poll(result.session_id, "run_flood")
    while poll["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        poll = service.poll(result.session_id, "run_flood")

    output = service.full_output(result.session_id, "run_flood")

    assert output["status"] == "completed"
    assert output["output_truncated"] is True
    assert output["total"] == len(output["output"])
    assert len(output["output"]) < 256
