"""Tests for the JAV v0.3.0 static code analyzer."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from analyzer import analyze_source

ROOT = Path(__file__).resolve().parent.parent


def _codes(source: str) -> set[str]:
    return {d.code for d in analyze_source(source, filename="sample.jav")}


def test_analyzer_detects_all_major_issues() -> None:
    source = """
    import math
    set unused_var to 42

    function unused_fn(x as number, x as number) -> number
        return "not a number"
        show x
    end

    show unknown_name
    let a as number = "bad"
    show a is equal to a
    if true
        show 1
    end
    show true is equal to 1
    return 5
    """
    codes = _codes(source)
    assert "E002" in codes  # undefined variable `unknown_name`
    assert "E003" in codes  # type mismatch (`let a as number = "bad"`, return mismatch)
    assert "E004" in codes  # top-level `return`
    assert "W001" in codes  # unused variable
    assert "W002" in codes  # unused function
    assert "W003" in codes  # unused import
    assert "W004" in codes  # unreachable code after return
    assert "W005" in codes  # self-comparison, constant `if true`, bool vs number
    assert "W006" in codes  # duplicate param `x`


def test_analyzer_detects_call_site_arg_type_mismatch() -> None:
    source = """
    function add(a as number, b as number) -> number
        return a + b
    end
    show add("oops", 2)
    """
    diags = analyze_source(source)
    assert any(d.code == "E003" and "parameter 'a'" in d.message for d in diags)


def test_analyzer_does_not_execute_code(tmp_path: Path) -> None:
    marker = tmp_path / "should_not_exist.txt"
    source = f"""
    import files
    files.write with "{marker}", "executed!"
    fail "boom"
    """
    analyze_source(source, filename="noexec.jav")
    assert not marker.exists()


def test_analyzer_cli_strict_and_clean(tmp_path: Path) -> None:
    warn_file = tmp_path / "warn.jav"
    warn_file.write_text("let unused = 1\n", encoding="utf-8")

    normal = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "analyze", str(warn_file)],
        capture_output=True,
        text=True,
    )
    assert normal.returncode == 0
    assert "W001" in normal.stdout

    strict = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "analyze", str(warn_file), "--strict"],
        capture_output=True,
        text=True,
    )
    assert strict.returncode == 1

    clean_file = tmp_path / "clean.jav"
    clean_file.write_text('let name as text = "Javed"\nshow name\n', encoding="utf-8")
    clean = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "analyze", str(clean_file), "--strict"],
        capture_output=True,
        text=True,
    )
    assert clean.returncode == 0
    assert "No issues found" in clean.stdout
