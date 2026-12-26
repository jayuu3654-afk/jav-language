"""Shared path-sandboxing and safety limits for JAV standard library modules."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from compiler.errors import JavSecurityError, JavTypeError
from compiler.runtime import jav_type_name

MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB safety limit for text/JSON reads


def resolve_safe_path(user_path: Any, sandbox_root: Path, *, fn_name: str) -> Path:
    """Resolve a user-supplied path and ensure it stays inside `sandbox_root`.

    Blocks null bytes, path traversal (`..`), symlinks pointing outside the
    sandbox, and absolute paths outside the project/workspace directory.
    """
    if not isinstance(user_path, str):
        raise JavTypeError(
            f"{fn_name} expects a text file path, got {jav_type_name(user_path)}.",
            suggestion=f'Example: {fn_name} with "notes.txt"',
        )
    if not user_path.strip():
        raise JavSecurityError(
            f"{fn_name} received an empty path.",
            suggestion='Provide a valid relative path such as "data/notes.txt".',
        )
    if "\0" in user_path:
        raise JavSecurityError(
            f"{fn_name} rejected a path containing a null character.",
            suggestion="Remove invalid characters from the file path.",
        )

    root = sandbox_root.resolve()
    candidate = Path(user_path)
    resolved = (candidate if candidate.is_absolute() else (root / candidate)).resolve()

    if not resolved.is_relative_to(root):
        raise JavSecurityError(
            f"Access denied: '{user_path}' is outside the allowed folder ({root}).",
            suggestion="Use a relative path inside your project folder (or pass --sandbox <dir> when running jav.py).",
        )
    return resolved
