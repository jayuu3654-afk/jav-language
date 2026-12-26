"""Built-in testing framework for JAV programs (`test` / `expect`)."""

from __future__ import annotations

from testing.runner import TestCaseResult, TestSuiteResult, discover_test_files, run_tests

__all__ = [
    "TestCaseResult",
    "TestSuiteResult",
    "discover_test_files",
    "run_tests",
]
