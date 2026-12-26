"""Automated tests for readable JAV error reporting."""

from __future__ import annotations

import pytest

from compiler.errors import (
    JavIndexError,
    JavNameError,
    JavRuntimeError,
    JavTypeError,
    JavZeroDivisionError,
)
from compiler.interpreter import Interpreter


def test_unknown_variable_matches_friendly_format() -> None:
    interp = Interpreter(output_fn=lambda _: None)
    source = 'set name to "Javed"\nset a to 1\nset b to 2\nshow username'
    with pytest.raises(JavNameError) as exc_info:
        interp.run_source(source, filename="hello.jav")

    formatted = exc_info.value.format_user_message()
    assert "Error in hello.jav, line 4:" in formatted
    assert "Unknown variable: username" in formatted
    assert "Suggestion:" in formatted
    assert "Traceback" not in formatted


def test_typo_suggestion_for_variable_name() -> None:
    interp = Interpreter(output_fn=lambda _: None)
    with pytest.raises(JavNameError) as exc_info:
        interp.run_source('set username to "Javed"\nshow usernmae', filename="typo.jav")
    assert "Did you mean 'username'?" in str(exc_info.value)


def test_division_by_zero_error() -> None:
    interp = Interpreter(output_fn=lambda _: None)
    with pytest.raises(JavZeroDivisionError) as exc_info:
        interp.run_source("show 10 / 0", filename="math.jav")
    assert "Cannot divide by zero." in str(exc_info.value)
    assert "line 1" in str(exc_info.value)


def test_type_error_on_invalid_arithmetic() -> None:
    interp = Interpreter(output_fn=lambda _: None)
    with pytest.raises(JavTypeError) as exc_info:
        interp.run_source('show 5 - "abc"', filename="types.jav")
    assert "Cannot subtract" in str(exc_info.value)


def test_index_out_of_range_and_missing_dict_key() -> None:
    interp = Interpreter(output_fn=lambda _: None)
    with pytest.raises(JavIndexError):
        interp.run_source("set xs to [1, 2]\nshow xs[5]")
    with pytest.raises(JavIndexError):
        interp.run_source('set d to {a: 1}\nshow d["b"]')


def test_wrong_argument_count_and_non_callable() -> None:
    interp = Interpreter(output_fn=lambda _: None)
    with pytest.raises(JavRuntimeError) as exc1:
        interp.run_source("function f with a, b\n    return a + b\nend\nshow f with 1")
    assert "expects 2 argument(s), got 1" in str(exc1.value)

    with pytest.raises(JavTypeError):
        interp.run_source("set n to 42\nshow n with 1")


def test_recursion_limit_raises_jav_error() -> None:
    interp = Interpreter(output_fn=lambda _: None)
    with pytest.raises(JavRuntimeError) as exc_info:
        interp.run_source("function boom\n    return boom()\nend\nboom()")
    assert "Maximum function call depth" in str(exc_info.value)
