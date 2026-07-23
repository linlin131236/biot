from __future__ import annotations

import subprocess
from pathlib import Path

from bolt_core.diff_service import DiffService


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result.stdout.strip()


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "bolt-test@example.invalid")
    _git(repo, "config", "user.name", "Bolt Test")
    (repo / "modified.txt").write_text("old\n", encoding="utf-8")
    (repo / "deleted.txt").write_text("delete me\n", encoding="utf-8")
    (repo / "renamed.txt").write_text("rename me\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")
    return repo


def test_collect_changes_returns_structured_git_and_content_status(tmp_path: Path):
    repo = _repo(tmp_path)
    (repo / "modified.txt").write_text("new\n", encoding="utf-8")
    (repo / "deleted.txt").unlink()
    _git(repo, "mv", "renamed.txt", "renamed-after.txt")
    (repo / "added.txt").write_text("added\n", encoding="utf-8")
    (repo / "binary.bin").write_bytes(b"\x00\x01\x02")

    changes = {change.path: change for change in DiffService(repo).collect_changes()}

    assert changes["modified.txt"].change_type == "modified"
    assert changes["deleted.txt"].change_type == "deleted"
    assert changes["renamed-after.txt"].change_type == "renamed"
    assert changes["renamed-after.txt"].old_path == "renamed.txt"
    assert changes["added.txt"].change_type == "added"
    assert changes["binary.bin"].change_type == "added"
    assert changes["binary.bin"].is_binary is True


def test_collect_changes_rejects_path_escape_from_git_status(tmp_path: Path):
    repo = _repo(tmp_path)
    service = DiffService(repo)

    assert service._normalize_status_path("../escape.txt") is None
    assert service._normalize_status_path("C:/Windows/win.ini") is None
    assert service._normalize_status_path("safe/file.txt") == "safe/file.txt"
