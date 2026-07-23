"""Background process management: spawn, poll, kill."""

import subprocess
import threading
import uuid
from dataclasses import dataclass
import os
import re
import signal

from bolt_core.command_security import parse_command_argv
from bolt_core.path_guard import PathGuard

_DEFAULT_MAX_OUTPUT = 1_048_576  # 1MB
_DEFAULT_MAX_COMPLETED_SESSIONS = 128
_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|authorization|password|private[_-]?key|secret|token|cookie)\s*[:=]\s*\S+"
)
_AUTH_HEADER = re.compile(r"(?i)\b(bearer|basic)\s+\S+")
_TOKEN_PREFIX = re.compile(
    r"(?i)(?<![a-z0-9_-])(?:sk-[a-z0-9_-]{6,}|(?:gh[pousr]_|github_pat_|xox[baprs]-|akia)[a-z0-9_-]+)"
)


@dataclass(frozen=True)
class BackgroundProcess:
    session_id: str
    command: str
    workdir: str
    status: str
    output: str
    task_id: str = ""
    runtime_id: str = ""
    kind: str = "agent"
    permission_level: str = "agent_approved"


class BackgroundExecutor:
    """Manages background processes without invoking a shell."""

    def __init__(self, workspace: str,
                 max_output_size: int = _DEFAULT_MAX_OUTPUT,
                 max_completed_sessions: int = _DEFAULT_MAX_COMPLETED_SESSIONS) -> None:
        self.workspace = workspace
        self._processes: dict[str, subprocess.Popen] = {}
        self._output: dict[str, str] = {}
        self._completed: dict[str, BackgroundProcess] = {}
        self._metadata: dict[str, tuple[str, str, str, str, str, str]] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.RLock()
        self._max_output_size = max_output_size
        self._max_completed_sessions = max(0, max_completed_sessions)

    def spawn(self, command: str, workdir: str | None = None,
              task_id: str = "", runtime_id: str = "",
              kind: str = "agent",
              permission_level: str = "agent_approved") -> BackgroundProcess:
        effective_workdir = workdir or self.workspace
        runtime_id = runtime_id or task_id
        check = PathGuard(self.workspace).check(effective_workdir)
        if not check.allowed:
            return BackgroundProcess("", command, effective_workdir, "failed", check.reason, task_id)
        if not check.path.is_dir():
            return BackgroundProcess("", command, effective_workdir, "failed", "workdir is not a directory", task_id)
        parsed, error = parse_command_argv(command)
        if error is not None or parsed is None:
            return BackgroundProcess("", command, effective_workdir, "failed", error or "invalid command", task_id)
        session_id = f"bg_{uuid.uuid4().hex[:12]}"
        try:
            proc = subprocess.Popen(
                parsed.argv, cwd=str(check.path), shell=False,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, **_process_group_kwargs(),
            )
        except OSError as exc:
            return BackgroundProcess(session_id, command, effective_workdir, "failed", str(exc), task_id)
        with self._lock:
            self._processes[session_id] = proc
            self._output[session_id] = ""
            self._metadata[session_id] = (
                command, effective_workdir, task_id, runtime_id, kind, permission_level,
            )
        thread = threading.Thread(target=self._reader, args=(session_id, proc), daemon=True)
        with self._lock:
            self._threads[session_id] = thread
        thread.start()
        return BackgroundProcess(session_id, command, effective_workdir, "running", "",
                                 task_id, runtime_id, kind, permission_level)

    def poll(self, session_id: str) -> BackgroundProcess:
        with self._lock:
            proc = self._processes.get(session_id)
        if proc is None:
            with self._lock:
                return self._completed.get(session_id, BackgroundProcess(session_id, "", "", "unknown", "session not found"))
        retcode = proc.poll()
        if retcode is None:
            with self._lock:
                output = self._output.get(session_id, "")
                metadata = self._metadata.get(session_id, (_display_args(proc.args), "", "", "", "agent", "agent_approved"))
            command, workdir, task_id, runtime_id, kind, permission_level = metadata
            return BackgroundProcess(session_id, command, workdir, "running", output,
                                     task_id, runtime_id, kind, permission_level)
        with self._lock:
            self._threads.pop(session_id, None)
            self._processes.pop(session_id, None)
            output = self._output.pop(session_id, "")
            metadata = self._metadata.pop(session_id, (_display_args(proc.args), "", "", "", "agent", "agent_approved"))
        status = "completed" if retcode == 0 else "failed"
        command, workdir, task_id, runtime_id, kind, permission_level = metadata
        completed = BackgroundProcess(session_id, command, workdir, status, output,
                                      task_id, runtime_id, kind, permission_level)
        with self._lock:
            self._remember_completed(completed)
        return completed

    def kill(self, session_id: str) -> BackgroundProcess:
        with self._lock:
            proc = self._processes.get(session_id)
        if proc is None:
            return BackgroundProcess(session_id, "", "", "unknown", "session not found")
        try:
            _terminate_process_tree(proc)
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _kill_process_tree(proc)
            proc.wait(timeout=5)
        with self._lock:
            self._threads.pop(session_id, None)
            self._processes.pop(session_id, None)
            output = self._output.pop(session_id, "")
            metadata = self._metadata.pop(session_id, (_display_args(proc.args), "", "", "", "agent", "agent_approved"))
        command, workdir, task_id, runtime_id, kind, permission_level = metadata
        completed = BackgroundProcess(session_id, command, workdir, "killed", output,
                                      task_id, runtime_id, kind, permission_level)
        with self._lock:
            self._remember_completed(completed)
        return completed

    def write_stdin(self, session_id: str, text: str) -> BackgroundProcess:
        with self._lock:
            proc = self._processes.get(session_id)
        if proc is None:
            return self.unknown(session_id)
        if proc.poll() is not None:
            return self.poll(session_id)
        try:
            if proc.stdin is None:
                return BackgroundProcess(session_id, "", "", "failed", "stdin is closed")
            proc.stdin.write(text)
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            return self.poll(session_id)
        return self.poll(session_id)

    def resize(self, session_id: str, cols: int, rows: int) -> dict:
        process = self.full_output(session_id)
        return {
            "session_id": session_id,
            "task_id": process.task_id,
            "status": process.status,
            "cols": max(1, min(cols, 1000)),
            "rows": max(1, min(rows, 1000)),
            "resize_supported": False,
        }

    def list_sessions(self) -> list[BackgroundProcess]:
        with self._lock:
            session_ids = list(self._processes.keys())
        active = [self.poll(sid) for sid in session_ids]
        with self._lock:
            completed = list(self._completed.values())
        listed = {process.session_id for process in active}
        return active + [process for process in completed if process.session_id not in listed]

    def full_output(self, session_id: str) -> BackgroundProcess:
        with self._lock:
            proc = self._processes.get(session_id)
        if proc is None:
            with self._lock:
                return self._completed.get(session_id, BackgroundProcess(session_id, "", "", "unknown", "session not found"))
        retcode = proc.poll()
        status = "running" if retcode is None else ("completed" if retcode == 0 else "failed")
        with self._lock:
            output = self._output.get(session_id, "")
            metadata = self._metadata.get(session_id, (_display_args(proc.args), "", "", "", "agent", "agent_approved"))
        command, workdir, task_id, runtime_id, kind, permission_level = metadata
        return BackgroundProcess(session_id, command, workdir, status, output,
                                 task_id, runtime_id, kind, permission_level)

    def unknown(self, session_id: str) -> BackgroundProcess:
        return BackgroundProcess(session_id, "", "", "unknown", "session not found")

    def _reader(self, session_id: str, proc: subprocess.Popen) -> None:
        try:
            if proc.stdout is None:
                return
            for line in proc.stdout:
                line = _redact_terminal_text(line)
                with self._lock:
                    current = self._output.get(session_id, "")
                if len(current) < self._max_output_size:
                    appended = current + line
                    if len(appended) > self._max_output_size:
                        appended = appended[:self._max_output_size] + "\n[output truncated]"
                    with self._lock:
                        self._output[session_id] = appended
        except Exception:
            pass

    def _remember_completed(self, process: BackgroundProcess) -> None:
        if self._max_completed_sessions == 0:
            return
        self._completed[process.session_id] = process
        while len(self._completed) > self._max_completed_sessions:
            self._completed.pop(next(iter(self._completed)))


def _display_args(args) -> str:
    if isinstance(args, list):
        return _redact_terminal_text(" ".join(str(arg) for arg in args))
    return _redact_terminal_text(str(args))


def _process_group_kwargs() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        _taskkill(proc.pid)
        return
    os.killpg(proc.pid, signal.SIGTERM)


def _kill_process_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        _taskkill(proc.pid)
        return
    os.killpg(proc.pid, signal.SIGKILL)


def _taskkill(pid: int) -> None:
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )


def _redact_terminal_text(text: str) -> str:
    text = _SENSITIVE_ASSIGNMENT.sub(lambda match: f"{match.group(1)}=[REDACTED]", text)
    text = _AUTH_HEADER.sub(lambda match: f"{match.group(1)} [REDACTED]", text)
    return _TOKEN_PREFIX.sub("[REDACTED]", text)
