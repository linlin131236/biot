"""Terminal process service: spawn, poll, kill, list, output."""

import json as _json

from bolt_core.background_executor import BackgroundExecutor
from bolt_core.tool_protocol import ToolRequest
from bolt_core.tool_executor import ToolExecution


class TerminalService:
    def __init__(self, workspace: str) -> None:
        self.executor = BackgroundExecutor(workspace)
        self.workspace = workspace

    def poll(self, session_id: str, task_id: str | None = None) -> dict:
        result = self.executor.poll(session_id)
        if task_id is not None and result.task_id != task_id:
            result = self.executor.unknown(session_id)
        return _process_dict(result, include_output=True)

    def kill(self, session_id: str, task_id: str | None = None) -> dict:
        if task_id is not None and self.executor.full_output(session_id).task_id != task_id:
            return _process_dict(self.executor.unknown(session_id), include_output=False)
        result = self.executor.kill(session_id)
        return _process_dict(result, include_output=False)

    def write_stdin(self, session_id: str, text: str,
                    task_id: str | None = None) -> dict:
        if task_id is not None and self.executor.full_output(session_id).task_id != task_id:
            return _process_dict(self.executor.unknown(session_id), include_output=False)
        result = self.executor.write_stdin(session_id, text[:65536])
        return _process_dict(result, include_output=False)

    def resize(self, session_id: str, cols: int, rows: int,
               task_id: str | None = None) -> dict:
        if task_id is not None and self.executor.full_output(session_id).task_id != task_id:
            return _process_dict(self.executor.unknown(session_id), include_output=False)
        return self.executor.resize(session_id, cols, rows)

    def list_sessions(self, task_id: str | None = None) -> list[dict]:
        sessions = self.executor.list_sessions()
        if task_id is not None:
            sessions = [p for p in sessions if p.task_id == task_id]
        return [_process_dict(p, include_output=False) for p in sessions]

    def close_task(self, task_id: str) -> dict:
        closed = 0
        for session in self.executor.list_sessions():
            if session.task_id == task_id and session.status == "running":
                self.executor.kill(session.session_id)
                closed += 1
        return {"task_id": task_id, "closed_terminals": closed}

    def full_output(self, session_id: str, task_id: str | None = None,
                    offset: int = 0, limit: int | None = None) -> dict:
        result = self.executor.full_output(session_id)
        if task_id is not None and result.task_id != task_id:
            result = self.executor.unknown(session_id)
        payload = _process_dict(result, include_output=True)
        if result.status != "unknown":
            payload.update(_slice_output(result.output, offset, limit))
        return payload

    def execute_tool(self, request: ToolRequest, task_id: str = "") -> ToolExecution:
        if request.tool == "terminal.spawn":
            command = str(request.payload.get("command", ""))
            workdir = str(request.payload.get("workdir", self.workspace))
            result = self.executor.spawn(command, workdir, task_id, task_id)
            if result.status == "failed":
                return ToolExecution(request.id, "failed", None, result.output)
            return ToolExecution(request.id, "executed",
                                 _json.dumps(_process_dict(result, include_output=False)), None)
        if request.tool == "terminal.poll":
            session_id = str(request.payload.get("session_id", ""))
            result = self.executor.poll(session_id)
            return ToolExecution(request.id, "executed",
                                 _json.dumps({"session_id": result.session_id, "status": result.status, "output": result.output}), None)
        if request.tool == "terminal.kill":
            session_id = str(request.payload.get("session_id", ""))
            result = self.executor.kill(session_id)
            return ToolExecution(request.id, "executed",
                                 _json.dumps({"session_id": result.session_id, "status": result.status}), None)
        return ToolExecution(request.id, "failed", None, f"unknown terminal operation: {request.tool}")


def _process_dict(process, include_output: bool) -> dict:
    payload = {
        "session_id": process.session_id,
        "terminal_id": process.session_id,
        "status": process.status,
        "command": process.command,
        "workdir": process.workdir,
        "cwd": process.workdir,
        "task_id": process.task_id,
        "runtime_id": process.runtime_id,
        "kind": process.kind,
        "permission_level": process.permission_level,
    }
    if include_output:
        payload["output"] = process.output
        payload["output_truncated"] = "[output truncated]" in process.output
    return payload


def _slice_output(output: str, offset: int, limit: int | None) -> dict:
    safe_offset = max(0, offset)
    safe_limit = 65536 if limit is None else max(0, min(limit, 65536))
    return {
        "output": output[safe_offset:safe_offset + safe_limit],
        "offset": safe_offset,
        "limit": safe_limit,
        "total": len(output),
        "output_truncated": "[output truncated]" in output,
    }
