"""Structured file-change collection for approval and diff review."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import shlex

from bolt_core.shell_executor import execute_shell_command
from bolt_core.tool_protocol import ToolRequest


@dataclass(frozen=True)
class FileChange:
    path: str
    change_type: str
    old_path: str | None = None
    is_binary: bool = False


class DiffService:
    def __init__(self, workspace: str | Path) -> None:
        self._workspace = Path(workspace).resolve()

    def collect_changes(self) -> list[FileChange]:
        status = self._git("status", "--porcelain=v1", "--find-renames")
        changes: list[FileChange] = []
        for line in status.splitlines():
            if len(line) < 4:
                continue
            code = line[:2]
            raw_path = line[3:]
            old_path: str | None = None
            change_type = _change_type(code)
            if change_type == "renamed":
                old_raw, separator, new_raw = raw_path.partition(" -> ")
                if not separator:
                    continue
                old_path = self._normalize_status_path(old_raw)
                path = self._normalize_status_path(new_raw)
            else:
                path = self._normalize_status_path(raw_path)
            if path is None:
                continue
            changes.append(
                FileChange(
                    path=path,
                    change_type=change_type,
                    old_path=old_path,
                    is_binary=self._is_binary_path(path) if change_type != "deleted" else False,
                )
            )
        return changes

    def _normalize_status_path(self, raw_path: str) -> str | None:
        raw_path = raw_path.strip().strip('"').replace("\\", "/")
        if not raw_path or ":" in raw_path:
            return None
        pure = PurePosixPath(raw_path)
        if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
            return None
        candidate = (self._workspace / Path(*pure.parts)).resolve()
        try:
            candidate.relative_to(self._workspace)
        except ValueError:
            return None
        return pure.as_posix()

    def _is_binary_path(self, relative_path: str) -> bool:
        path = self._workspace / Path(*PurePosixPath(relative_path).parts)
        if not path.exists() or not path.is_file():
            return False
        try:
            chunk = path.read_bytes()[:8192]
        except OSError:
            return True
        return b"\x00" in chunk

    def _git(self, *args: str) -> str:
        outcome = execute_shell_command(
            ToolRequest.create("shell", "git-inspect", {"command": shlex.join(["git", *args])}),
            str(self._workspace),
        )
        if outcome.status != "executed":
            raise RuntimeError(outcome.error or "git command failed")
        return outcome.output or ""


def _change_type(code: str) -> str:
    if "R" in code:
        return "renamed"
    if "D" in code:
        return "deleted"
    if "A" in code or code == "??":
        return "added"
    return "modified"
