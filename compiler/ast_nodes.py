"""Abstract Syntax Tree (AST) node definitions for the JAV language.

These dataclasses are intentionally independent of the Python runtime so that
future backends (bytecode VM, transpiler, or native compiler) can reuse the
same front-end AST without modification.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Node:
    """Base class for every AST node."""

    line: int
    column: int


@dataclass(frozen=True)
class Program(Node):
    """Root node representing a complete JAV source file or REPL chunk."""

    statements: list[Statement]


# ---------------------------------------------------------------------------
# Statements
# ---------------------------------------------------------------------------


class Statement(Node):
    """Base class for executable statements."""


@dataclass(frozen=True)
class ShowStmt(Statement):
    """Displays one or more values: `show expr [, expr ...]`."""

    expressions: list[Expr]


@dataclass(frozen=True)
class SetStmt(Statement):
    """Assigns a value to a variable, list index, or dictionary field.

    Supports both `set x to expr` and `let x [as type] = expr`.
    """

    target: Identifier | IndexExpr | MemberExpr
    value: Expr
    type_annotation: str | None = None
    keyword: str = "set"


@dataclass(frozen=True)
class ElseIfBranch:
    """Single `else if condition ...` branch inside an IfStmt."""

    condition: Expr
    body: list[Statement]
    line: int
    column: int


@dataclass(frozen=True)
class IfStmt(Statement):
    """Conditional branching: `if ... else if ... else ... end`."""

    condition: Expr
    then_body: list[Statement]
    elif_branches: list[ElseIfBranch]
    else_body: list[Statement]


@dataclass(frozen=True)
class RepeatStmt(Statement):
    """Counted loop: `repeat <count> times ... end`."""

    count: Expr
    body: list[Statement]


@dataclass(frozen=True)
class WhileStmt(Statement):
    """Condition-controlled loop: `while <condition> ... end`."""

    condition: Expr
    body: list[Statement]


@dataclass(frozen=True)
class ForEachStmt(Statement):
    """Collection loop: `for each <item> in <iterable> ... end`."""

    variable: str
    iterable: Expr
    body: list[Statement]


@dataclass(frozen=True)
class FunctionStmt(Statement):
    """Function declaration: `[async] function <name> [with params | (params)] [-> type] ... end`."""

    name: str
    params: list[str]
    body: list[Statement]
    param_types: dict[str, str] | None = None
    return_type: str | None = None
    use_parens: bool = False
    is_async: bool = False


@dataclass(frozen=True)
class ReturnStmt(Statement):
    """Returns a value (or nothing) from a function."""

    value: Expr | None


@dataclass(frozen=True)
class StopStmt(Statement):
    """Exits the nearest enclosing loop (`stop`)."""


@dataclass(frozen=True)
class SkipStmt(Statement):
    """Skips to the next iteration of the nearest enclosing loop (`skip`)."""


@dataclass(frozen=True)
class ImportStmt(Statement):
    """Imports a module by name or file path."""

    target: str
    is_path: bool
    alias: str | None = None


@dataclass(frozen=True)
class TryStmt(Statement):
    """Error handling block: `try ... catch [name] ... end`."""

    try_body: list[Statement]
    error_name: str | None
    catch_body: list[Statement]


@dataclass(frozen=True)
class FailStmt(Statement):
    """Explicitly raises a JAV runtime error."""

    message: Expr


@dataclass(frozen=True)
class TestStmt(Statement):
    """Test case declaration: `test "description" ... end`."""

    name: str
    body: list[Statement]


@dataclass(frozen=True)
class ExpectStmt(Statement):
    """Assertion statement: `expect <actual> <matcher> [<expected>]`."""

    actual: Expr
    matcher: str
    expected: Expr | None = None


@dataclass(frozen=True)
class ExprStmt(Statement):
    """An expression evaluated as a standalone statement."""

    expression: Expr


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------


class Expr(Node):
    """Base class for value-producing expressions."""


@dataclass(frozen=True)
class LiteralExpr(Expr):
    """Primitive literal: number, string, boolean, or nothing."""

    value: Any


@dataclass(frozen=True)
class Identifier(Expr):
    """Reference to a named variable or function."""

    name: str


@dataclass(frozen=True)
class ListExpr(Expr):
    """List literal: `[expr1, expr2, ...]`."""

    elements: list[Expr]


@dataclass(frozen=True)
class DictEntry:
    """Single key-value entry inside a dictionary literal."""

    key: Expr
    value: Expr


@dataclass(frozen=True)
class DictExpr(Expr):
    """Dictionary literal: `{key: value, ...}`."""

    entries: list[DictEntry]


@dataclass(frozen=True)
class UnaryExpr(Expr):
    """Prefix unary operation (`-x`, `not x`)."""

    operator: str
    operand: Expr


@dataclass(frozen=True)
class AwaitExpr(Expr):
    """Asynchronous await expression (`await expr`)."""

    operand: Expr


@dataclass(frozen=True)
class BinaryExpr(Expr):
    """Binary operation (arithmetic, comparison, logical, containment)."""

    left: Expr
    operator: str
    right: Expr


@dataclass(frozen=True)
class CallExpr(Expr):
    """Function call: `fn with a, b` or `fn(a, b)`."""

    callee: Expr
    arguments: list[Expr]


@dataclass(frozen=True)
class IndexExpr(Expr):
    """Subscript lookup: `target[index]`."""

    target: Expr
    index: Expr


@dataclass(frozen=True)
class MemberExpr(Expr):
    """Attribute lookup: `target.name`."""

    target: Expr
    name: str
