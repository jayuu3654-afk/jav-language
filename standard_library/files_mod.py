"""Safe, sandboxed File I/O standard library module (`files`) for JAV."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from compiler.errors import JavFileError, JavTypeError
from compiler.runtime import JavModule, JavNativeFunction, jav_type_name
from standard_library.sandbox import MAX_FILE_BYTES, resolve_safe_path


def _read_text_file(path_value: Any, sandbox_root: Path, fn_name: str) -> str:
    resolved = resolve_safe_path(path_value, sandbox_root, fn_name=fn_name)
    if not resolved.exists():
        raise JavFileError(
            f"File not found: '{path_value}'",
            suggestion="Check the file path or call files.exists first.",
        )
    if resolved.is_dir():
        raise JavFileError(
            f"Cannot read '{path_value}' because it is a directory, not a file.",
            suggestion="Use files.list_dir to inspect directory contents.",
        )
    try:
        size = resolved.stat().st_size
        if size > MAX_FILE_BYTES:
            raise JavFileError(
                f"File '{path_value}' is too large ({size} bytes; limit is {MAX_FILE_BYTES} bytes).",
                suggestion="Read smaller text files to avoid running out of memory.",
            )
        return resolved.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise JavFileError(
            f"File '{path_value}' is not valid UTF-8 text.",
            suggestion="Only UTF-8 text files can be read with files.read.",
        )
    except OSError as err:
        raise JavFileError(
            f"Could not read file '{path_value}': {err.strerror or err}",
            suggestion="Check that you have permission to read this file.",
        )


def _write_text_file(
    path_value: Any,
    content: Any,
    sandbox_root: Path,
    *,
    mode: str,
    fn_name: str,
) -> bool:
    if not isinstance(content, str):
        raise JavTypeError(
            f"{fn_name} expects text content, got {jav_type_name(content)}.",
            suggestion="Convert the value using to_text before writing it to a file.",
        )
    resolved = resolve_safe_path(path_value, sandbox_root, fn_name=fn_name)
    if resolved.exists() and resolved.is_dir():
        raise JavFileError(
            f"Cannot write to '{path_value}' because it is a directory.",
            suggestion="Provide a file path such as 'folder/notes.txt'.",
        )
    try:
        if not resolved.parent.exists():
            resolved.parent.mkdir(parents=True, exist_ok=True)
        with resolved.open(mode, encoding="utf-8") as fh:
            fh.write(content)
        return True
    except OSError as err:
        raise JavFileError(
            f"Could not write to file '{path_value}': {err.strerror or err}",
            suggestion="Check the path name and directory permissions.",
        )


def build_files_module(sandbox_root: Path) -> JavModule:
    """Create a sandboxed `files` module bound to `sandbox_root`."""

    def _read(path: Any) -> str:
        return _read_text_file(path, sandbox_root, "files.read")

    def _write(path: Any, content: Any) -> bool:
        return _write_text_file(path, content, sandbox_root, mode="w", fn_name="files.write")

    def _append(path: Any, content: Any) -> bool:
        return _write_text_file(path, content, sandbox_root, mode="a", fn_name="files.append")

    def _exists(path: Any) -> bool:
        return resolve_safe_path(path, sandbox_root, fn_name="files.exists").exists()

    def _is_file(path: Any) -> bool:
        return resolve_safe_path(path, sandbox_root, fn_name="files.is_file").is_file()

    def _is_dir(path: Any) -> bool:
        return resolve_safe_path(path, sandbox_root, fn_name="files.is_dir").is_dir()

    def _make_dir(path: Any) -> bool:
        resolved = resolve_safe_path(path, sandbox_root, fn_name="files.make_dir")
        if resolved.exists() and not resolved.is_dir():
            raise JavFileError(
                f"Cannot create directory '{path}': a file already exists at that path.",
                suggestion="Choose a different directory name.",
            )
        try:
            resolved.mkdir(parents=True, exist_ok=True)
            return True
        except OSError as err:
            raise JavFileError(
                f"Could not create directory '{path}': {err.strerror or err}",
                suggestion="Check the directory name and permissions.",
            )

    def _list_dir(path: Any = ".") -> list[str]:
        resolved = resolve_safe_path(path, sandbox_root, fn_name="files.list_dir")
        if not resolved.exists():
            raise JavFileError(
                f"Directory not found: '{path}'",
                suggestion="Check the path or create it with files.make_dir.",
            )
        if not resolved.is_dir():
            raise JavFileError(
                f"'{path}' is a file, not a directory.",
                suggestion="Pass a directory path to files.list_dir.",
            )
        try:
            return sorted(entry.name for entry in resolved.iterdir())
        except OSError as err:
            raise JavFileError(
                f"Could not list directory '{path}': {err.strerror or err}",
                suggestion="Check that you have permission to open this directory.",
            )

    return JavModule(
        name="files",
        exports={
            "read": JavNativeFunction("files.read", _read, 1, 1),
            "write": JavNativeFunction("files.write", _write, 2, 2),
            "append": JavNativeFunction("files.append", _append, 2, 2),
            "exists": JavNativeFunction("files.exists", _exists, 1, 1),
            "is_file": JavNativeFunction("files.is_file", _is_file, 1, 1),
            "is_dir": JavNativeFunction("files.is_dir", _is_dir, 1, 1),
            "make_dir": JavNativeFunction("files.make_dir", _make_dir, 1, 1),
            "list_dir": JavNativeFunction("files.list_dir", _list_dir, 0, 1),
        },
    )
