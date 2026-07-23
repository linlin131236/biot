"""Small atomic text-write helper for approved file mutations."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4


def _filesystem_path(path: Path) -> str:
    """Return a Windows extended path only when the native path is long."""
    value = os.fspath(path)
    if os.name != "nt" or len(value) < 240 or value.startswith("\\\\?\\"):
        return value
    if value.startswith("\\\\"):
        return "\\\\?\\UNC\\" + value[2:]
    return "\\\\?\\" + value


def atomic_write_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    target = path.resolve()
    os.makedirs(_filesystem_path(target.parent), exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    native_target = _filesystem_path(target)
    native_tmp = _filesystem_path(tmp)
    try:
        descriptor = os.open(native_tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding=encoding, newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(native_tmp, native_target)
    finally:
        try:
            if os.path.exists(native_tmp):
                os.unlink(native_tmp)
        except OSError:
            pass


def atomic_write_json(path: Path, value: object) -> None:
    content = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    atomic_write_text(path, content)
