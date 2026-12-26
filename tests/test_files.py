"""Automated tests for the sandboxed `files` standard library module."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.errors import JavFileError, JavSecurityError, JavTypeError
from compiler.interpreter import Interpreter
from standard_library.sandbox import MAX_FILE_BYTES


def _run_in_sandbox(source: str, sandbox: Path) -> list[str]:
    out: list[str] = []
    interp = Interpreter(output_fn=out.append, sandbox_root=sandbox)
    interp.run_source(source, filename="files_test.jav")
    return out


def test_files_read_write_append_dirs(tmp_path: Path) -> None:
    source = """
    import files

    show files.exists with "notes/todo.txt"
    files.make_dir with "notes/sub"
    show files.is_dir with "notes/sub"
    files.write with "notes/todo.txt", "first\\n"
    files.append with "notes/todo.txt", "second\\n"
    show files.exists with "notes/todo.txt"
    show files.is_file with "notes/todo.txt"
    show files.read with "notes/todo.txt"
    show files.list_dir with "notes"
    """
    assert _run_in_sandbox(source, tmp_path) == [
        "false",
        "true",
        "true",
        "true",
        "first\nsecond\n",
        "['sub', 'todo.txt']",
    ]


def test_files_blocks_path_traversal_and_outside_absolute_paths(tmp_path: Path) -> None:
    sandbox = tmp_path / "workspace"
    sandbox.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")

    with pytest.raises(JavSecurityError):
        _run_in_sandbox('import files\nshow files.read with "../secret.txt"', sandbox)

    with pytest.raises(JavSecurityError):
        _run_in_sandbox(f'import files\nshow files.read with "{outside}"', sandbox)

    with pytest.raises(JavSecurityError):
        _run_in_sandbox('import files\nfiles.write with "../evil.txt", "nope"', sandbox)

    with pytest.raises(JavSecurityError):
        _run_in_sandbox('import files\nshow files.exists with "../secret.txt"', sandbox)

    with pytest.raises(JavSecurityError):
        _run_in_sandbox('import files\nfiles.read with "a\\0b.txt"', sandbox)


def test_files_blocks_symlink_escape(tmp_path: Path) -> None:
    sandbox = tmp_path / "workspace"
    sandbox.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("nope", encoding="utf-8")
    link = sandbox / "escape.txt"
    link.symlink_to(outside)

    with pytest.raises(JavSecurityError):
        _run_in_sandbox('import files\nshow files.read with "escape.txt"', sandbox)


def test_files_friendly_error_cases(tmp_path: Path) -> None:
    (tmp_path / "folder").mkdir()
    bad_utf8 = tmp_path / "bad.bin"
    bad_utf8.write_bytes(b"\xff\xfe\x00\x01")

    with pytest.raises(JavFileError):
        _run_in_sandbox('import files\nshow files.read with "missing.txt"', tmp_path)

    with pytest.raises(JavFileError):
        _run_in_sandbox('import files\nshow files.read with "folder"', tmp_path)

    with pytest.raises(JavFileError):
        _run_in_sandbox('import files\nshow files.read with "bad.bin"', tmp_path)

    with pytest.raises(JavTypeError):
        _run_in_sandbox('import files\nfiles.write with "num.txt", 123', tmp_path)

    # Size limit check
    big = tmp_path / "big.txt"
    big.write_bytes(b"a" * (MAX_FILE_BYTES + 10))
    with pytest.raises(JavFileError) as exc_info:
        _run_in_sandbox('import files\nshow files.read with "big.txt"', tmp_path)
    assert "too large" in str(exc_info.value)
