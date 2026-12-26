"""Tests for JAV v0.3.0 optional type annotations and `let` syntax."""

from __future__ import annotations

import pytest

from compiler.errors import JavTypeError
from compiler.interpreter import Interpreter


def _run(source: str) -> list[str]:
    out: list[str] = []
    Interpreter(output_fn=out.append).run_source(source, filename="types_v3.jav")
    return out


def test_typed_let_and_set_declarations() -> None:
    source = """
    let name as text = "Javed"
    let age as number = 16
    let pi as decimal = 3.14
    let active as bool = true
    let items as list = [1, 2, 3]
    let info as dict = {k: "v"}
    let empty as none = nothing
    set score as number to 95.5
    let untyped = "dynamic"
    show name, age, pi, active, items, info, empty, score, untyped
    """
    assert _run(source) == [
        "Javed 16 3.14 true [1, 2, 3] {'k': 'v'} nothing 95.5 dynamic"
    ]


def test_no_silent_conversion_and_reassignment_check() -> None:
    with pytest.raises(JavTypeError) as exc1:
        _run('let age as number = "16"')
    assert "expected number, got text" in str(exc1.value)

    with pytest.raises(JavTypeError) as exc2:
        _run("let flag as number = true")
    assert "expected number, got bool" in str(exc2.value)

    with pytest.raises(JavTypeError) as exc3:
        _run('let count as number = 1\nset count to "two"')
    assert "expected number, got text" in str(exc3.value)


def test_typed_function_params_and_return_types() -> None:
    source = """
    function add(a as number, b as number) -> number
        return a + b
    end

    function greet with person as text -> text
        return "Hi " + person
    end

    show add(5, 10)
    show greet with "Javed"
    """
    assert _run(source) == ["15", "Hi Javed"]

    # Wrong argument type
    with pytest.raises(JavTypeError) as exc_arg:
        _run('function add(a as number, b as number) -> number\n    return a + b\nend\nshow add("5", 10)')
    assert "parameter 'a'" in str(exc_arg.value)

    # Wrong return value
    with pytest.raises(JavTypeError) as exc_ret:
        _run('function bad() -> number\n    return "oops"\nend\nshow bad()')
    assert "return value of function 'bad'" in str(exc_ret.value)

    # Missing return value falls off end as `nothing`
    with pytest.raises(JavTypeError) as exc_none:
        _run("function missing() -> number\n    let x = 1\nend\nshow missing()")
    assert "expected number, got none" in str(exc_none.value)


def test_unknown_type_annotation_rejected() -> None:
    with pytest.raises(JavTypeError) as exc:
        _run('let x as unicorn = "magic"')
    assert "Unknown type annotation" in str(exc.value)
