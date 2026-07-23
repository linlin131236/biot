"""Filesystem helpers for copying managed runtime bundles on Windows."""

from __future__ import annotations

import os
from pathlib import Path
import shutil


def copy_runtime_tree(source: str | Path, destination: str | Path) -> None:
    """Copy a runtime payload tree, preserving fail-fast copytree semantics.

    Windows test sandboxes can create long destination paths; using the extended
    path prefix prevents false negatives while preserving the same source and
    destination tree contents.
    """
    source_root = Path(_extended_windows_path(source))
    destination_root = Path(_extended_windows_path(destination))
    os.makedirs(destination_root)
    for directory, directories, filenames in os.walk(source_root):
        parent = Path(directory)
        relative = parent.relative_to(source_root)
        target_parent = destination_root / relative
        os.makedirs(target_parent, exist_ok=True)
        for name in directories:
            os.makedirs(target_parent / name, exist_ok=True)
        for name in filenames:
            shutil.copy2(parent / name, target_parent / name, follow_symlinks=False)


def _extended_windows_path(path: str | Path) -> str:
    resolved = str(Path(path).resolve())
    if os.name != "nt" or resolved.startswith("\\\\?\\"):
        return resolved
    if resolved.startswith("\\\\"):
        return "\\\\?\\UNC\\" + resolved[2:]
    return "\\\\?\\" + resolved
