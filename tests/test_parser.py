"""Automated tests for the JAV parser and AST builder."""

from __future__ import annotations

import pytest

from compiler.ast_nodes import (
    BinaryExpr,
    CallExpr,
    DictExpr,
    ForEachStmt,
    FunctionStmt,
    IfStmt,
    ImportStmt,
    ListExpr,
    RepeatStmt,
    ReturnStmt,
    SetStmt,
    ShowStmt,
    TryStmt,
    WhileStmt,
)
from compiler.errors import JavParseError
from compiler.lexer import Lexer
from compiler.parser import Parser


def _parse(source: str, filename: str = "test.jav"):
    tokens = Lexer(source, filename=filename).tokenize()
    return Parser(tokens, filename=filename, source_lines=source.splitlines()).parse()


def test_parse_set_and_show() -> None:
    prog = _parse('set name to "Javed"\nshow "Hello " + name')
    assert len(prog.statements) == 2
    assert isinstance(prog.statements[0], SetStmt)
    assert isinstance(prog.statements[1], ShowStmt)
    assert isinstance(prog.statements[1].expressions[0], BinaryExpr)


def test_arithmetic_precedence_and_power() -> None:
    prog = _parse("set x to 2 + 3 * 4 ** 2")
    stmt = prog.statements[0]
    assert isinstance(stmt, SetStmt)
    # 2 + (3 * (4 ** 2))
    assert isinstance(stmt.value, BinaryExpr)
    assert stmt.value.operator == "+"
    assert isinstance(stmt.value.right, BinaryExpr)
    assert stmt.value.right.operator == "*"
    assert isinstance(stmt.value.right.right, BinaryExpr)
    assert stmt.value.right.right.operator == "**"


def test_english_comparison_operators() -> None:
    cases = [
        ("a is above b", ">"),
        ("a is below b", "<"),
        ("a is at least b", ">="),
        ("a is at most b", "<="),
        ("a is equal to b", "=="),
        ("a is not equal to b", "!="),
        ("a is not above b", "<="),
        ("a is not below b", ">="),
        ("a is greater than b", ">"),
        ("a is less than b", "<"),
        ("a is b", "=="),
        ("a is not b", "!="),
        ("a contains b", "contains"),
        ("a in b", "in"),
        ("a not in b", "not_in"),
    ]
    for source, expected_op in cases:
        prog = _parse(f"show {source}")
        expr = prog.statements[0].expressions[0]  # type: ignore[attr-defined]
        assert isinstance(expr, BinaryExpr), f"Failed for {source}"
        assert expr.operator == expected_op, f"Expected {expected_op} for {source}, got {expr.operator}"


def test_parse_if_elif_else() -> None:
    source = """
    if age is above 18
        show "Adult"
    else if age is at least 13
        show "Teen"
    else
        show "Child"
    end
    """
    prog = _parse(source)
    stmt = prog.statements[0]
    assert isinstance(stmt, IfStmt)
    assert len(stmt.elif_branches) == 1
    assert len(stmt.else_body) == 1


def test_parse_loops_and_functions() -> None:
    source = """
    repeat 5 times
        show "hi"
    end
    while x is below 3
        set x to x + 1
    end
    for each item in items
        show item
    end
    function add with a, b
        return a + b
    end
    """
    prog = _parse(source)
    assert isinstance(prog.statements[0], RepeatStmt)
    assert isinstance(prog.statements[1], WhileStmt)
    assert isinstance(prog.statements[2], ForEachStmt)
    fn = prog.statements[3]
    assert isinstance(fn, FunctionStmt)
    assert fn.name == "add"
    assert fn.params == ["a", "b"]
    assert isinstance(fn.body[0], ReturnStmt)


def test_parse_collections_and_calls() -> None:
    source = """
    set nums to [1, 2, 3,]
    set person to {name: "Javed", "age": 16}
    show add with 1, 2
    show add(3, 4)
    """
    prog = _parse(source)
    assert isinstance(prog.statements[0].value, ListExpr)  # type: ignore[attr-defined]
    assert isinstance(prog.statements[1].value, DictExpr)  # type: ignore[attr-defined]
    assert isinstance(prog.statements[2].expressions[0], CallExpr)  # type: ignore[attr-defined]
    assert isinstance(prog.statements[3].expressions[0], CallExpr)  # type: ignore[attr-defined]


def test_parse_import_and_try() -> None:
    source = """
    import math as m
    import "utils.jav"
    try
        fail "boom"
    catch err
        show err
    end
    """
    prog = _parse(source)
    assert isinstance(prog.statements[0], ImportStmt)
    assert prog.statements[0].alias == "m"
    assert isinstance(prog.statements[1], ImportStmt)
    assert prog.statements[1].is_path is True
    assert isinstance(prog.statements[2], TryStmt)
    assert prog.statements[2].error_name == "err"


def test_helpful_parse_errors() -> None:
    with pytest.raises(JavParseError) as exc1:
        _parse("set x = 5")
    assert "Use 'to' instead of '='" in str(exc1.value)

    with pytest.raises(JavParseError) as exc2:
        _parse("if age is above 18:\n    show age\nend")
    assert "does not use ':'" in str(exc2.value)

    with pytest.raises(JavParseError) as exc3:
        _parse("if true\n    show 1")
    assert "end" in str(exc3.value)

    with pytest.raises(JavParseError) as exc4:
        _parse("end")
    assert "Unexpected 'end'" in str(exc4.value)
