"""Safe Git worktree lifecycle for task execution."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shlex
import shutil

from bolt_core.shell_executor import execute_shell_command
from bolt_core.tool_protocol import ToolRequest
from bolt_core.worktree_models import TaskWorktreeRecord

_TASK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_WINDOWS_DEVICES = {
    "con", "prn", "aux", "nul",
    *(f"com{index}" for index in range(1, 10)),
    *(f"lpt{index}" for index in range(1, 10)),
}
_MIN_WORKTREE_FREE_BYTES = 64 * 1024 * 1024


class WorktreePolicyError(RuntimeError):
    """Raised when a task worktree would violate a safety boundary."""


class WorktreeService:
    def __init__(
        self, source_path: str | Path, *, repository=None, workspace_id: str | None = None,
        min_free_bytes: int = _MIN_WORKTREE_FREE_BYTES,
    ) -> None:
        if repository is not None and workspace_id is None:
            raise ValueError("repository-backed worktrees require a workspace_id")
        self._source_path = Path(source_path).resolve()
        self._repository = repository
        self._workspace_id = workspace_id
        if not isinstance(min_free_bytes, int) or min_free_bytes < 0:
            raise ValueError("min_free_bytes must be a non-negative integer")
        self._min_free_bytes = min_free_bytes

    def create_task_worktree(self, task_id: str) -> TaskWorktreeRecord:
        safe_task_id = _validate_task_id(task_id)
        source = self._resolve_git_root()
        if shutil.disk_usage(source).free < self._min_free_bytes:
            raise WorktreePolicyError("insufficient disk space for task worktree")
        if self._git(source, "status", "--porcelain=v1"):
            raise WorktreePolicyError("source repository is dirty")

        base_commit = self._git(source, "rev-parse", "HEAD")
        source_branch = self._git(source, "branch", "--show-current") or "HEAD"
        branch_name = f"bolt/{safe_task_id}"
        if self._branch_exists(source, branch_name):
            raise WorktreePolicyError("task branch already exists")

        worktree_root = (source / ".bolt" / "worktrees").resolve()
        _reject_reparse_point(worktree_root, "worktree root")
        worktree_path = (worktree_root / safe_task_id).resolve()
        _ensure_within(worktree_path, worktree_root, "worktree path")
        if worktree_path.exists():
            raise WorktreePolicyError("task worktree already exists")

        worktree_root.mkdir(parents=True, exist_ok=True)
        self._ignore_task_worktrees(source)
        try:
            self._git(source, "worktree", "add", "-b", branch_name, str(worktree_path), base_commit)
        except WorktreePolicyError:
            raise
        except Exception as error:
            raise WorktreePolicyError("failed to create task worktree") from error

        record = TaskWorktreeRecord(
            task_id=safe_task_id,
            source_path=source,
            worktree_path=worktree_path,
            base_commit=base_commit,
            source_branch=source_branch,
            branch_name=branch_name,
            revision=0,
        )
        if self._repository is not None:
            self._repository.save_task_worktree(self._workspace_id, record)
        return record

    def verify_source_ready(self, record: TaskWorktreeRecord) -> None:
        source = self._resolve_git_root()
        if source != record.source_path.resolve():
            raise WorktreePolicyError("source path does not match task worktree record")
        if self._git(source, "status", "--porcelain=v1"):
            raise WorktreePolicyError("source repository is dirty")
        if self._git(source, "rev-parse", "HEAD") != record.base_commit:
            raise WorktreePolicyError("source base commit changed")

    def _resolve_git_root(self) -> Path:
        if not self._source_path.exists():
            raise WorktreePolicyError("source path does not exist")
        root = self._git(self._source_path, "rev-parse", "--show-toplevel")
        if not root:
            raise WorktreePolicyError("source path is not a git repository")
        resolved = Path(root).resolve()
        if resolved != self._source_path:
            raise WorktreePolicyError("source path is not a git repository root")
        return resolved

    def _branch_exists(self, cwd: Path, branch_name: str) -> bool:
        return bool(self._git(cwd, "branch", "--list", branch_name))

    def _ignore_task_worktrees(self, source: Path) -> None:
        exclude = source / ".git" / "info" / "exclude"
        line = ".bolt/worktrees/"
        existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        if line not in existing.splitlines():
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8", newline="\n") as handle:
                if existing and not existing.endswith("\n"):
                    handle.write("\n")
                handle.write(f"{line}\n")

    def _git(self, cwd: Path, *args: str) -> str:
        outcome = execute_shell_command(
            ToolRequest.create("shell", "git-worktree", {"command": shlex.join(["git", *args])}),
            str(cwd),
        )
        if outcome.status != "executed":
            raise WorktreePolicyError(outcome.error or "git command failed")
        return (outcome.output or "").strip()


def _validate_task_id(task_id: str) -> str:
    if not isinstance(task_id, str) or _TASK_ID.fullmatch(task_id) is None:
        raise WorktreePolicyError("invalid task id")
    if task_id.startswith(".") or task_id.endswith("."):
        raise WorktreePolicyError("invalid task id")
    if any(character in task_id for character in ("/", "\\", ":", "\x00")):
        raise WorktreePolicyError("invalid task id")
    stem = task_id.split(".", 1)[0].casefold()
    if stem in _WINDOWS_DEVICES:
        raise WorktreePolicyError("invalid task id")
    return task_id


def _ensure_within(path: Path, root: Path, label: str) -> None:
    try:
        path.relative_to(root)
    except ValueError:
        raise WorktreePolicyError(f"{label} escapes worktree root") from None


def _reject_reparse_point(path: Path, label: str) -> None:
    if not path.exists():
        return
    if path.is_symlink():
        raise WorktreePolicyError(f"{label} is a reparse point")
    if os.name == "nt":
        try:
            if path.stat().st_file_attributes & getattr(os.stat_result, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
                raise WorktreePolicyError(f"{label} is a reparse point")
        except AttributeError:
            return
