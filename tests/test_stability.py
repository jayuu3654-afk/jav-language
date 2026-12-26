"""Regression tests for bugs and edge cases found in the v0.2.0 stability audit."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.errors import (
    JavImportError,
    JavParseError,
    JavRuntimeError,
    JavTypeError,
    JavZeroDivisionError,
)
from compiler.interpreter import Interpreter


def _run(source: str, *, search_paths: list[Path] | None = None, filename: str = "test.jav") -> list[str]:
    out: list[str] = []
    interp = Interpreter(output_fn=out.append, search_paths=search_paths)
    interp.run_source(source, filename=filename)
    return out


def test_unhashable_dict_keys_raise_jav_type_error() -> None:
    # Literal list key is rejected cleanly at parse time
    with pytest.raises(JavParseError):
        _run("set d to {[1, 2]: 3}")

    # Runtime list/dict keys raise JavTypeError instead of raw Python TypeError
    cases = [
        "set d to {}\nset d[[1, 2]] to 3",
        "set d to {}\nshow d[[1, 2]]",
        "set d to {}\nshow d contains [1, 2]",
        "set d to {}\nshow has_key with d, {a: 1}",
    ]
    for source in cases:
        with pytest.raises(JavTypeError) as exc_info:
            _run(source)
        assert "Dictionary key cannot be" in str(exc_info.value)


def test_cyclic_list_and_dict_format_safely() -> None:
    source = """
    set a to [1]
    append with a, a
    show a

    set d to {name: "loop"}
    set d.self to d
    show d
    """
    assert _run(source) == [
        "[1, [...]]",
        "{'name': 'loop', 'self': {...}}",
    ]


def test_keyword_dictionary_keys_allowed() -> None:
    source = """
    set d to {contains: true, in: "yes", equals: 42}
    show d.contains, d.in, d.equals
    """
    assert _run(source) == ["true yes 42"]


def test_or_equal_to_does_not_steal_or_token() -> None:
    source = """
    show 5 is above or equal to 5
    show 4 is below or equal to 4
    show 5 is greater than or equal to 6
    show 5 is less than or equal to 5
    """
    assert _run(source) == ["true", "true", "false", "true"]

    # Ensure `is above` followed by `or` without `equal to` fails cleanly instead of silently swallowing `or`
    with pytest.raises(JavParseError):
        _run("show 5 is above or true")


def test_min_max_reject_mixed_booleans_and_numbers() -> None:
    with pytest.raises(JavTypeError):
        _run("show min_of with true, 2")
    with pytest.raises(JavTypeError):
        _run("show max_of with [false, 1]")
    assert _run('show min_of with "b", "a", "c"') == ["a"]


def test_power_overflow_and_zero_negative_power() -> None:
    with pytest.raises(JavZeroDivisionError):
        _run("show 0 ** -1")
    with pytest.raises(JavRuntimeError):
        _run("show 10.0 ** 1000")
    with pytest.raises(JavZeroDivisionError):
        _run("import math\nshow math.pow with 0, -2")
    with pytest.raises(JavRuntimeError):
        _run("import math\nshow math.pow with 10.0, 1000")


def test_non_utf8_module_import_raises_jav_import_error(tmp_path: Path) -> None:
    bad_mod = tmp_path / "binary_mod.jav"
    bad_mod.write_bytes(b"\xff\xfe\x00\x80invalid")
    with pytest.raises(JavImportError) as exc_info:
        _run('import "binary_mod.jav"', search_paths=[tmp_path])
    assert "Cannot read module" in str(exc_info.value)


def test_nested_closures_and_loop_scoping_preserved() -> None:
    source = """
    set total to 0
    repeat 4 times
        set x to 2
        set total to total + x
    end
    show total

    function outer with a
        function middle with b
            function inner with c
                return a + b + c
            end
            return inner
        end
        return middle
    end
    set step1 to outer with 10
    set step2 to step1 with 20
    show step2 with 5
    """
    assert _run(source) == ["8", "35"]
