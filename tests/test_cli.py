"""Automated tests for the JAV CLI and interactive REPL."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run_cli(*args: str, stdin_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        input=stdin_text,
        text=True,
        capture_output=True,
        cwd=str(ROOT),
    )


def test_cli_version_and_help() -> None:
    ver = _run_cli("version")
    assert ver.returncode == 0
    assert "JAV Programming Language v" in ver.stdout

    hlp = _run_cli("help")
    assert hlp.returncode == 0
    assert "python jav.py run" in hlp.stdout


def test_cli_run_hello_example() -> None:
    res = _run_cli("run", "examples/hello.jav")
    assert res.returncode == 0
    assert res.stdout.splitlines() == [
        "Hello Javed",
        "16",
        "You are growing",
        "Welcome to JAV",
        "Welcome to JAV",
        "Welcome to JAV",
    ]


def test_cli_check_tokens_ast() -> None:
    chk = _run_cli("check", "examples/hello.jav")
    assert chk.returncode == 0
    assert "valid JAV syntax" in chk.stdout

    toks = _run_cli("tokens", "examples/hello.jav")
    assert toks.returncode == 0
    assert "Token(SET" in toks.stdout

    ast = _run_cli("ast", "examples/hello.jav")
    assert ast.returncode == 0
    assert "Program(" in ast.stdout


def test_cli_hides_python_traceback_by_default(tmp_path: Path) -> None:
    bad = tmp_path / "bad.jav"
    bad.write_text("show unknown_var\n", encoding="utf-8")

    normal = _run_cli("run", str(bad))
    assert normal.returncode == 1
    assert "Unknown variable: unknown_var" in normal.stderr
    assert "Traceback (most recent call last)" not in normal.stderr

    debug = _run_cli("run", str(bad), "--debug")
    assert debug.returncode == 1
    assert "Traceback (most recent call last)" in debug.stderr


def test_cli_repl_interactive_multiline() -> None:
    repl_input = "\n".join(
        [
            'set x to 5',
            'function double with n',
            '    return n * 2',
            'end',
            'double with x',
            'exit',
        ]
    ) + "\n"
    res = _run_cli(stdin_text=repl_input)
    assert res.returncode == 0
    assert "10" in res.stdout
