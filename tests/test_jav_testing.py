"""Tests for the native JAV v0.3.0 testing framework (`test` / `expect`)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from compiler.interpreter import Interpreter
from testing import run_tests

ROOT = Path(__file__).resolve().parent.parent


def test_native_jav_test_runner_pass_and_isolation(tmp_path: Path) -> None:
    test_file = tmp_path / "calc_test.jav"
    test_file.write_text(
        """
function add(a as number, b as number) -> number
    return a + b
end

test "addition works"
    let result = add(5, 10)
    expect result to_equal 15
    expect result to_not_equal 14
    expect result to_be 15
    expect result to_be_above 10
    expect result to_be_below 20
end

test "collections and unary matchers"
    let items = ["jav", "python"]
    expect items to_contain "jav"
    expect "hello world" to_contain "world"
    expect true to_be_true
    expect false to_be_false
    expect nothing to_be_none
end

test "scope isolation"
    # `result` from the first test must not exist here
    try
        show result
        fail "result leaked across tests!"
    catch err
        expect err to_contain "Unknown variable"
    end
end
""",
        encoding="utf-8",
    )
    suite = run_tests(test_file)
    assert suite.ok
    assert suite.passed == 3
    assert suite.failed == 0
    assert suite.errors == 0


def test_native_jav_test_runner_failures_and_cli_exit_code(tmp_path: Path) -> None:
    bad_file = tmp_path / "fail_test.jav"
    bad_file.write_text(
        """
test "passes"
    expect 2 + 2 to_equal 4
end

test "fails"
    expect 2 + 2 to_equal 5
end
""",
        encoding="utf-8",
    )
    res = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "test", str(bad_file), "--verbose"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 1
    assert "PASS" in res.stdout
    assert "FAIL" in res.stdout
    assert "Expected 5, got 4" in res.stdout
    assert "1 passed, 1 failed" in res.stdout


def test_jav_run_skips_test_blocks() -> None:
    out: list[str] = []
    interp = Interpreter(output_fn=out.append)
    interp.run_source(
        'show "main"\ntest "skipped during run"\n    expect 1 to_equal 2\nend\nshow "done"\n'
    )
    assert out == ["main", "done"]
