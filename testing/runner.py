"""Native test discovery, isolated execution, and reporting for JAV."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from compiler.ast_nodes import Program, TestStmt
from compiler.errors import JavError
from compiler.interpreter import Interpreter
from compiler.lexer import Lexer
from compiler.parser import Parser
from compiler.runtime import Environment


@dataclass
class TestCaseResult:
    """Outcome of executing a single `test "..."` block."""

    name: str
    filename: str
    line: int
    status: str  # "passed" | "failed" | "error"
    duration_ms: float
    message: str | None = None
    failure_line: int | None = None


@dataclass
class TestSuiteResult:
    """Aggregated outcome across all discovered JAV test files."""

    results: list[TestCaseResult] = field(default_factory=list)
    file_errors: list[tuple[str, str]] = field(default_factory=list)
    duration_ms: float = 0.0

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.status == "passed")

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == "failed")

    @property
    def errors(self) -> int:
        return sum(1 for r in self.results if r.status == "error") + len(self.file_errors)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def ok(self) -> bool:
        return self.failed == 0 and self.errors == 0


def discover_test_files(target: Path | None = None) -> list[Path]:
    """Find `.jav` test files given a path, or auto-discover inside `tests/` and `.`."""
    if target is not None:
        if target.is_file():
            return [target]
        if target.is_dir():
            return sorted(
                p
                for p in target.rglob("*.jav")
                if "jav_packages" not in p.parts and ".venv" not in p.parts
            )
        return []

    cwd = Path.cwd()
    found: list[Path] = []
    tests_dir = cwd / "tests"
    if tests_dir.is_dir():
        found.extend(sorted(tests_dir.rglob("*.jav")))
    for pattern in ("test_*.jav", "*_test.jav"):
        for p in sorted(cwd.glob(pattern)):
            if p not in found:
                found.append(p)
    return found


def _run_test_file(file_path: Path, *, sandbox_root: Path | None = None) -> tuple[list[TestCaseResult], str | None]:
    """Execute all `test "..."` blocks in a single `.jav` file with scope isolation."""
    try:
        source = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        return [], f"Could not read test file '{file_path}': {err}"

    source_lines = source.splitlines()
    try:
        tokens = Lexer(source, filename=str(file_path)).tokenize()
        program: Program = Parser(tokens, filename=str(file_path), source_lines=source_lines).parse()
    except JavError as err:
        return [], err.format_user_message()

    tests = [s for s in program.statements if isinstance(s, TestStmt)]
    if not tests:
        return [], None

    setup_stmts = [s for s in program.statements if not isinstance(s, TestStmt)]
    results: list[TestCaseResult] = []

    resolved_root = (sandbox_root or file_path.resolve().parent).resolve()
    interpreter = Interpreter(
        output_fn=lambda _: None,  # Suppress `show` noise during test runs
        search_paths=[file_path.resolve().parent],
        sandbox_root=resolved_root,
    )
    interpreter.current_filename = str(file_path)
    interpreter.current_source_lines = source_lines

    # Run top-level declarations/imports once before individual tests
    try:
        for stmt in setup_stmts:
            interpreter._exec_stmt(stmt)
    except JavError as err:
        return [], f"Setup error in {file_path}:\n{err.format_user_message()}"

    for test_stmt in tests:
        start = time.perf_counter()
        isolated_env = Environment(parent=interpreter.global_env)
        prev_env = interpreter.current_env
        interpreter.current_env = isolated_env
        try:
            for stmt in test_stmt.body:
                interpreter._exec_stmt(stmt)
            elapsed = (time.perf_counter() - start) * 1000.0
            results.append(
                TestCaseResult(
                    name=test_stmt.name,
                    filename=str(file_path),
                    line=test_stmt.line,
                    status="passed",
                    duration_ms=elapsed,
                )
            )
        except JavError as err:
            elapsed = (time.perf_counter() - start) * 1000.0
            is_assertion = err.error_type == "AssertionError"
            results.append(
                TestCaseResult(
                    name=test_stmt.name,
                    filename=str(file_path),
                    line=test_stmt.line,
                    status="failed" if is_assertion else "error",
                    duration_ms=elapsed,
                    message=err.message,
                    failure_line=err.line,
                )
            )
        finally:
            interpreter.current_env = prev_env

    return results, None


def run_tests(target: Path | None = None, *, sandbox_root: Path | None = None) -> TestSuiteResult:
    """Discover and run JAV tests, returning aggregated structured results."""
    suite = TestSuiteResult()
    start_all = time.perf_counter()
    files = discover_test_files(target)

    for f in files:
        file_results, file_err = _run_test_file(f, sandbox_root=sandbox_root)
        suite.results.extend(file_results)
        if file_err is not None:
            suite.file_errors.append((str(f), file_err))

    suite.duration_ms = (time.perf_counter() - start_all) * 1000.0
    return suite
