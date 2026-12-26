"""Static code analyzer for the JAV programming language.

Examines the AST without executing any user code. Detects:
- E001: Syntax / lexical errors
- E002: Undefined variables or functions
- E003: Type mismatches (annotated variables, params, returns, invalid ops)
- E004: Misplaced `return`, `stop`, or `skip`
- W001: Unused variables
- W002: Unused functions
- W003: Unused imports
- W004: Unreachable code after `return`, `stop`, `skip`, or `fail`
- W005: Suspicious comparisons or constant branch conditions
- W006: Duplicate declarations (params, functions, dict keys, test names)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from compiler.ast_nodes import (
    AwaitExpr,
    BinaryExpr,
    CallExpr,
    DictExpr,
    ExpectStmt,
    Expr,
    ExprStmt,
    FailStmt,
    ForEachStmt,
    FunctionStmt,
    Identifier,
    IfStmt,
    ImportStmt,
    IndexExpr,
    ListExpr,
    LiteralExpr,
    MemberExpr,
    Program,
    RepeatStmt,
    ReturnStmt,
    SetStmt,
    ShowStmt,
    SkipStmt,
    Statement,
    StopStmt,
    TestStmt,
    TryStmt,
    UnaryExpr,
    WhileStmt,
)
from compiler.errors import JavError, JavTypeError
from compiler.lexer import Lexer
from compiler.parser import Parser
from compiler.runtime import is_number
from formatter.code_formatter import discover_jav_files
from standard_library import create_builtins
from typechecker.types import normalize_type_name, types_compatible


@dataclass(frozen=True)
class Diagnostic:
    """Single static analysis finding."""

    filename: str
    line: int
    column: int
    severity: str  # "error" | "warning" | "info"
    code: str
    message: str
    suggestion: str | None = None

    def format(self) -> str:
        header = f"{self.filename}:{self.line}:{self.column} [{self.severity.upper()} {self.code}] {self.message}"
        if self.suggestion:
            return f"{header}\n  Suggestion: {self.suggestion}"
        return header


@dataclass
class _Symbol:
    name: str
    kind: str  # "var" | "function" | "import" | "param" | "loop" | "builtin"
    line: int
    column: int
    used: bool = False
    declared_type: str | None = None
    inferred_type: str | None = None
    param_types: dict[str, str] = field(default_factory=dict)
    param_list: list[str] = field(default_factory=list)
    param_count: int | None = None
    return_type: str | None = None


class _Scope:
    def __init__(self, parent: _Scope | None = None) -> None:
        self.parent = parent
        self.symbols: dict[str, _Symbol] = {}

    def define(self, sym: _Symbol) -> None:
        self.symbols[sym.name] = sym

    def resolve(self, name: str) -> _Symbol | None:
        cur: _Scope | None = self
        while cur is not None:
            if name in cur.symbols:
                return cur.symbols[name]
            cur = cur.parent
        return None


class StaticAnalyzer:
    """AST-based static analyzer that never executes JAV programs."""

    def __init__(self, filename: str = "<stdin>") -> None:
        self.filename = filename
        self.diagnostics: list[Diagnostic] = []
        self._builtin_names = set(create_builtins().keys())
        self._scopes: list[_Scope] = []
        self._in_function_depth = 0
        self._in_loop_depth = 0
        self._current_return_type: str | None = None
        self._current_fn_name: str | None = None
        self._seen_test_names: set[str] = set()

    def analyze(self, program: Program) -> list[Diagnostic]:
        """Run all static checks on a parsed Program AST."""
        root = _Scope()
        for name in self._builtin_names:
            root.define(_Symbol(name=name, kind="builtin", line=0, column=0, used=True))

        self._scopes = [root]

        # Pre-declare top-level functions and imports so forward references work
        self._predeclare_functions(program.statements, root)
        self._check_block(program.statements, check_unreachable=True)
        self._report_unused(root, is_global=True)
        return sorted(self.diagnostics, key=lambda d: (d.line, d.column, d.code))

    def _emit(
        self,
        *,
        line: int,
        column: int,
        severity: str,
        code: str,
        message: str,
        suggestion: str | None = None,
    ) -> None:
        self.diagnostics.append(
            Diagnostic(
                filename=self.filename,
                line=line,
                column=column,
                severity=severity,
                code=code,
                message=message,
                suggestion=suggestion,
            )
        )

    @property
    def _scope(self) -> _Scope:
        return self._scopes[-1]

    def _predeclare_functions(self, stmts: list[Statement], scope: _Scope) -> None:
        seen_funcs: dict[str, int] = {}
        for stmt in stmts:
            if isinstance(stmt, FunctionStmt):
                if stmt.name in seen_funcs:
                    self._emit(
                        line=stmt.line,
                        column=stmt.column,
                        severity="warning",
                        code="W006",
                        message=f"Duplicate function declaration: '{stmt.name}' (first defined on line {seen_funcs[stmt.name]}).",
                        suggestion="Rename or remove the duplicate function definition.",
                    )
                else:
                    seen_funcs[stmt.name] = stmt.line
                norm_params: dict[str, str] = {}
                for p, t in (stmt.param_types or {}).items():
                    try:
                        norm_params[p] = normalize_type_name(t)
                    except JavTypeError as err:
                        self._emit(
                            line=stmt.line,
                            column=stmt.column,
                            severity="error",
                            code="E003",
                            message=err.message,
                            suggestion=err.suggestion,
                        )
                norm_ret: str | None = None
                if stmt.return_type is not None:
                    try:
                        norm_ret = normalize_type_name(stmt.return_type)
                    except JavTypeError as err:
                        self._emit(
                            line=stmt.line,
                            column=stmt.column,
                            severity="error",
                            code="E003",
                            message=err.message,
                            suggestion=err.suggestion,
                        )
                scope.define(
                    _Symbol(
                        name=stmt.name,
                        kind="function",
                        line=stmt.line,
                        column=stmt.column,
                        declared_type="function",
                        inferred_type="function",
                        param_types=norm_params,
                        param_list=list(stmt.params),
                        param_count=len(stmt.params),
                        return_type=norm_ret,
                    )
                )

    def _check_block(self, stmts: list[Statement], *, check_unreachable: bool) -> None:
        terminated = False
        for stmt in stmts:
            if terminated and check_unreachable:
                self._emit(
                    line=stmt.line,
                    column=stmt.column,
                    severity="warning",
                    code="W004",
                    message="Unreachable code after terminating statement.",
                    suggestion="Remove this code or move it before 'return', 'stop', 'skip', or 'fail'.",
                )
                terminated = False  # Report once per dead block start

            self._check_stmt(stmt)
            if isinstance(stmt, (ReturnStmt, StopStmt, SkipStmt, FailStmt)):
                terminated = True

    def _check_stmt(self, stmt: Statement) -> None:
        if isinstance(stmt, ShowStmt):
            for e in stmt.expressions:
                self._check_expr(e)
            return

        if isinstance(stmt, SetStmt):
            val_type = self._check_expr(stmt.value)
            norm_ann: str | None = None
            if stmt.type_annotation is not None:
                try:
                    norm_ann = normalize_type_name(stmt.type_annotation)
                except JavTypeError as err:
                    self._emit(
                        line=stmt.line,
                        column=stmt.column,
                        severity="error",
                        code="E003",
                        message=err.message,
                        suggestion=err.suggestion,
                    )

            if isinstance(stmt.target, Identifier):
                name = stmt.target.name
                existing = self._scope.symbols.get(name)

                if norm_ann is not None and not types_compatible(val_type, norm_ann):
                    self._emit(
                        line=stmt.line,
                        column=stmt.column,
                        severity="error",
                        code="E003",
                        message=f"Type mismatch for '{name}': expected {norm_ann}, got {val_type}.",
                        suggestion=f"Assign a {norm_ann} value to '{name}'.",
                    )

                if existing is not None and existing.declared_type is not None and norm_ann is None:
                    if not types_compatible(val_type, existing.declared_type):
                        self._emit(
                            line=stmt.line,
                            column=stmt.column,
                            severity="error",
                            code="E003",
                            message=f"Type mismatch reassigning '{name}': expected {existing.declared_type}, got {val_type}.",
                            suggestion=f"Keep '{name}' as {existing.declared_type}.",
                        )

                if existing is None or existing.kind == "builtin":
                    self._scope.define(
                        _Symbol(
                            name=name,
                            kind="var",
                            line=stmt.line,
                            column=stmt.column,
                            declared_type=norm_ann,
                            inferred_type=norm_ann or val_type,
                        )
                    )
                else:
                    if norm_ann is not None:
                        existing.declared_type = norm_ann
                    existing.inferred_type = norm_ann or val_type
            else:
                self._check_expr(stmt.target)
            return

        if isinstance(stmt, IfStmt):
            self._check_condition(stmt.condition)
            self._check_block(stmt.then_body, check_unreachable=True)
            for branch in stmt.elif_branches:
                self._check_condition(branch.condition)
                self._check_block(branch.body, check_unreachable=True)
            if stmt.else_body:
                self._check_block(stmt.else_body, check_unreachable=True)
            return

        if isinstance(stmt, RepeatStmt):
            count_type = self._check_expr(stmt.count)
            if count_type is not None and not types_compatible(count_type, "number"):
                self._emit(
                    line=stmt.count.line,
                    column=stmt.count.column,
                    severity="error",
                    code="E003",
                    message=f"Repeat count must be a number, got {count_type}.",
                    suggestion="Use a whole number such as: repeat 5 times",
                )
            self._in_loop_depth += 1
            try:
                self._check_block(stmt.body, check_unreachable=True)
            finally:
                self._in_loop_depth -= 1
            return

        if isinstance(stmt, WhileStmt):
            self._check_condition(stmt.condition)
            self._in_loop_depth += 1
            try:
                self._check_block(stmt.body, check_unreachable=True)
            finally:
                self._in_loop_depth -= 1
            return

        if isinstance(stmt, ForEachStmt):
            self._check_expr(stmt.iterable)
            self._scope.define(
                _Symbol(name=stmt.variable, kind="loop", line=stmt.line, column=stmt.column, used=True)
            )
            self._in_loop_depth += 1
            try:
                self._check_block(stmt.body, check_unreachable=True)
            finally:
                self._in_loop_depth -= 1
            return

        if isinstance(stmt, FunctionStmt):
            # Ensure nested functions are registered in current scope
            if stmt.name not in self._scope.symbols:
                self._predeclare_functions([stmt], self._scope)
            fn_sym = self._scope.symbols.get(stmt.name)

            # Check duplicate parameter names
            seen_params: set[str] = set()
            fn_scope = _Scope(parent=self._scope)
            for param in stmt.params:
                if param in seen_params:
                    self._emit(
                        line=stmt.line,
                        column=stmt.column,
                        severity="warning",
                        code="W006",
                        message=f"Duplicate parameter name '{param}' in function '{stmt.name}'.",
                        suggestion="Give each parameter a unique name.",
                    )
                seen_params.add(param)
                p_type = fn_sym.param_types.get(param) if fn_sym else None
                fn_scope.define(
                    _Symbol(
                        name=param,
                        kind="param",
                        line=stmt.line,
                        column=stmt.column,
                        used=True,
                        declared_type=p_type,
                        inferred_type=p_type,
                    )
                )

            self._predeclare_functions(stmt.body, fn_scope)
            self._scopes.append(fn_scope)
            self._in_function_depth += 1
            prev_ret = self._current_return_type
            prev_fn = self._current_fn_name
            self._current_return_type = fn_sym.return_type if fn_sym else None
            self._current_fn_name = stmt.name
            try:
                self._check_block(stmt.body, check_unreachable=True)
                self._report_unused(fn_scope, is_global=False)
            finally:
                self._current_return_type = prev_ret
                self._current_fn_name = prev_fn
                self._in_function_depth -= 1
                self._scopes.pop()
            return

        if isinstance(stmt, ReturnStmt):
            if self._in_function_depth == 0:
                self._emit(
                    line=stmt.line,
                    column=stmt.column,
                    severity="error",
                    code="E004",
                    message="'return' used outside of a function.",
                    suggestion="Move 'return' inside a 'function ... end' block.",
                )
            ret_type = self._check_expr(stmt.value) if stmt.value is not None else "none"
            if self._current_return_type is not None and not types_compatible(ret_type, self._current_return_type):
                self._emit(
                    line=stmt.line,
                    column=stmt.column,
                    severity="error",
                    code="E003",
                    message=f"Return type mismatch in '{self._current_fn_name}': expected {self._current_return_type}, got {ret_type}.",
                    suggestion=f"Return a {self._current_return_type} value or update the '->' return type.",
                )
            return

        if isinstance(stmt, StopStmt):
            if self._in_loop_depth == 0:
                self._emit(
                    line=stmt.line,
                    column=stmt.column,
                    severity="error",
                    code="E004",
                    message="'stop' used outside of a loop.",
                    suggestion="Place 'stop' inside a 'repeat', 'while', or 'for' loop.",
                )
            return

        if isinstance(stmt, SkipStmt):
            if self._in_loop_depth == 0:
                self._emit(
                    line=stmt.line,
                    column=stmt.column,
                    severity="error",
                    code="E004",
                    message="'skip' used outside of a loop.",
                    suggestion="Place 'skip' inside a 'repeat', 'while', or 'for' loop.",
                )
            return

        if isinstance(stmt, ImportStmt):
            bind_name = stmt.alias or (Path(stmt.target).stem if stmt.is_path else stmt.target)
            self._scope.define(
                _Symbol(
                    name=bind_name,
                    kind="import",
                    line=stmt.line,
                    column=stmt.column,
                    declared_type="module",
                    inferred_type="module",
                )
            )
            return

        if isinstance(stmt, TryStmt):
            self._check_block(stmt.try_body, check_unreachable=True)
            if stmt.error_name is not None:
                self._scope.define(
                    _Symbol(
                        name=stmt.error_name,
                        kind="loop",
                        line=stmt.line,
                        column=stmt.column,
                        used=True,
                        inferred_type="text",
                    )
                )
            self._check_block(stmt.catch_body, check_unreachable=True)
            return

        if isinstance(stmt, FailStmt):
            self._check_expr(stmt.message)
            return

        if isinstance(stmt, TestStmt):
            if stmt.name in self._seen_test_names:
                self._emit(
                    line=stmt.line,
                    column=stmt.column,
                    severity="warning",
                    code="W006",
                    message=f"Duplicate test name: '{stmt.name}'.",
                    suggestion="Give every test block a unique descriptive name.",
                )
            self._seen_test_names.add(stmt.name)
            test_scope = _Scope(parent=self._scope)
            self._predeclare_functions(stmt.body, test_scope)
            self._scopes.append(test_scope)
            try:
                self._check_block(stmt.body, check_unreachable=True)
                self._report_unused(test_scope, is_global=False)
            finally:
                self._scopes.pop()
            return

        if isinstance(stmt, ExpectStmt):
            self._check_expr(stmt.actual)
            if stmt.expected is not None:
                self._check_expr(stmt.expected)
            return

        if isinstance(stmt, ExprStmt):
            self._check_expr(stmt.expression)
            return

    def _check_condition(self, expr: Expr) -> None:
        self._check_expr(expr)
        if isinstance(expr, LiteralExpr) and isinstance(expr.value, bool):
            self._emit(
                line=expr.line,
                column=expr.column,
                severity="warning",
                code="W005",
                message=f"Condition is always {'true' if expr.value else 'false'}.",
                suggestion="Replace the constant boolean with a real comparison or remove the redundant branch.",
            )

    def _check_expr(self, expr: Expr) -> str | None:
        """Analyze an expression and return its statically inferred type (or None if dynamic)."""
        if isinstance(expr, LiteralExpr):
            val = expr.value
            if val is None:
                return "none"
            if isinstance(val, bool):
                return "bool"
            if isinstance(val, float):
                return "decimal"
            if is_number(val):
                return "number"
            if isinstance(val, str):
                return "text"
            return None

        if isinstance(expr, Identifier):
            sym = self._scope.resolve(expr.name)
            if sym is None:
                self._emit(
                    line=expr.line,
                    column=expr.column,
                    severity="error",
                    code="E002",
                    message=f"Undefined variable: '{expr.name}'.",
                    suggestion=f"Declare '{expr.name}' with `set {expr.name} to ...` or `let {expr.name} = ...` before using it.",
                )
                return None
            sym.used = True
            return sym.declared_type or sym.inferred_type

        if isinstance(expr, ListExpr):
            for el in expr.elements:
                self._check_expr(el)
            return "list"

        if isinstance(expr, DictExpr):
            seen_keys: set[object] = set()
            for entry in expr.entries:
                if isinstance(entry.key, LiteralExpr):
                    k = entry.key.value
                    if k in seen_keys:
                        self._emit(
                            line=entry.key.line,
                            column=entry.key.column,
                            severity="warning",
                            code="W006",
                            message=f"Duplicate dictionary key: {k!r}.",
                            suggestion="Remove or rename the duplicate key.",
                        )
                    seen_keys.add(k)
                else:
                    self._check_expr(entry.key)
                self._check_expr(entry.value)
            return "dict"

        if isinstance(expr, AwaitExpr):
            self._check_expr(expr.operand)
            return None

        if isinstance(expr, UnaryExpr):
            op_type = self._check_expr(expr.operand)
            if expr.operator == "not":
                return "bool"
            if expr.operator == "-":
                if op_type is not None and not types_compatible(op_type, "number"):
                    self._emit(
                        line=expr.line,
                        column=expr.column,
                        severity="error",
                        code="E003",
                        message=f"Cannot negate a {op_type} value.",
                        suggestion="Use unary '-' only with numbers.",
                    )
                return "number"
            return None

        if isinstance(expr, BinaryExpr):
            left_t = self._check_expr(expr.left)
            right_t = self._check_expr(expr.right)
            op = expr.operator

            # Suspicious self-comparison: x is equal to x
            if op in ("==", "!=", "<", "<=", ">", ">="):
                if isinstance(expr.left, Identifier) and isinstance(expr.right, Identifier):
                    if expr.left.name == expr.right.name:
                        self._emit(
                            line=expr.line,
                            column=expr.column,
                            severity="warning",
                            code="W005",
                            message=f"Suspicious self-comparison: '{expr.left.name}' compared to itself.",
                            suggestion="Check whether you meant to compare two different variables.",
                        )
                if (left_t == "bool" and right_t in ("number", "decimal")) or (
                    right_t == "bool" and left_t in ("number", "decimal")
                ):
                    if op in ("==", "!="):
                        self._emit(
                            line=expr.line,
                            column=expr.column,
                            severity="warning",
                            code="W005",
                            message="Comparing a boolean directly with a number (in JAV, true is never equal to 1).",
                            suggestion="Compare values of the same type.",
                        )
                return "bool"

            if op in ("and", "or", "contains", "in", "not_in"):
                return "bool"

            if op == "+":
                if left_t == "text" or right_t == "text":
                    return "text"
                if left_t in ("number", "decimal") and right_t in ("number", "decimal"):
                    return "decimal" if ("decimal" in (left_t, right_t)) else "number"
                if left_t == "list" and right_t == "list":
                    return "list"
                return None

            if op in ("-", "/", "%", "**"):
                if (left_t is not None and not types_compatible(left_t, "number")) or (
                    right_t is not None and not types_compatible(right_t, "number")
                ):
                    self._emit(
                        line=expr.line,
                        column=expr.column,
                        severity="error",
                        code="E003",
                        message=f"Operator '{op}' expects numbers, got {left_t or 'unknown'} and {right_t or 'unknown'}.",
                        suggestion=f"Use '{op}' only with numeric values.",
                    )
                return "decimal" if op == "/" else "number"

            if op == "*":
                if left_t == "text" and right_t == "number":
                    return "text"
                if left_t in ("number", "decimal") and right_t in ("number", "decimal"):
                    return "number"
                return None

            return None

        if isinstance(expr, CallExpr):
            self._check_expr(expr.callee)
            arg_types = [self._check_expr(a) for a in expr.arguments]
            if isinstance(expr.callee, Identifier):
                sym = self._scope.resolve(expr.callee.name)
                if sym is not None and sym.kind == "function":
                    if sym.param_count is not None and len(expr.arguments) != sym.param_count:
                        self._emit(
                            line=expr.line,
                            column=expr.column,
                            severity="error",
                            code="E003",
                            message=f"Function '{sym.name}' expects {sym.param_count} argument(s), got {len(expr.arguments)}.",
                            suggestion=f"Pass exactly {sym.param_count} argument(s).",
                        )
                    elif sym.param_types and sym.param_list:
                        for param_name, arg_expr, arg_t in zip(sym.param_list, expr.arguments, arg_types):
                            expected_t = sym.param_types.get(param_name)
                            if expected_t is not None and not types_compatible(arg_t, expected_t):
                                self._emit(
                                    line=arg_expr.line,
                                    column=arg_expr.column,
                                    severity="error",
                                    code="E003",
                                    message=f"Argument type mismatch for parameter '{param_name}' in '{sym.name}': expected {expected_t}, got {arg_t}.",
                                    suggestion=f"Pass a {expected_t} value for '{param_name}'.",
                                )
                    if sym.return_type is not None:
                        return sym.return_type
            return None

        if isinstance(expr, IndexExpr):
            self._check_expr(expr.target)
            self._check_expr(expr.index)
            return None

        if isinstance(expr, MemberExpr):
            self._check_expr(expr.target)
            return None

        return None

    def _report_unused(self, scope: _Scope, *, is_global: bool) -> None:
        for sym in scope.symbols.values():
            if sym.name.startswith("_") or sym.used:
                continue
            if sym.kind == "var":
                self._emit(
                    line=sym.line,
                    column=sym.column,
                    severity="warning",
                    code="W001",
                    message=f"Unused variable: '{sym.name}'.",
                    suggestion=f"Remove '{sym.name}' or prefix it with '_' if intentionally unused.",
                )
            elif sym.kind == "function" and not is_global:
                self._emit(
                    line=sym.line,
                    column=sym.column,
                    severity="warning",
                    code="W002",
                    message=f"Unused function: '{sym.name}'.",
                    suggestion=f"Call '{sym.name}' or remove it.",
                )
            elif sym.kind == "function" and is_global:
                self._emit(
                    line=sym.line,
                    column=sym.column,
                    severity="warning",
                    code="W002",
                    message=f"Unused function: '{sym.name}'.",
                    suggestion=f"Call '{sym.name}' or prefix it with '_' if it is exported for another module.",
                )
            elif sym.kind == "import":
                self._emit(
                    line=sym.line,
                    column=sym.column,
                    severity="warning",
                    code="W003",
                    message=f"Unused import: '{sym.name}'.",
                    suggestion=f"Remove 'import {sym.name}' if it is not needed.",
                )


def analyze_source(source: str, *, filename: str = "<stdin>") -> list[Diagnostic]:
    """Lex, parse, and statically analyze JAV source text without executing it."""
    source_lines = source.splitlines()
    try:
        tokens = Lexer(source, filename=filename).tokenize()
        program = Parser(tokens, filename=filename, source_lines=source_lines).parse()
    except JavError as err:
        return [
            Diagnostic(
                filename=err.filename,
                line=err.line or 1,
                column=err.column or 1,
                severity="error",
                code="E001",
                message=err.message,
                suggestion=err.suggestion,
            )
        ]
    return StaticAnalyzer(filename=filename).analyze(program)


def analyze_file(path: Path) -> list[Diagnostic]:
    """Statically analyze a single `.jav` file."""
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        return [
            Diagnostic(
                filename=str(path),
                line=1,
                column=1,
                severity="error",
                code="E001",
                message=f"Could not read file: {err}",
                suggestion="Make sure the file is readable UTF-8 text.",
            )
        ]
    return analyze_source(source, filename=str(path))


def analyze_path(target: Path) -> list[Diagnostic]:
    """Statically analyze a file or all `.jav` files in a directory."""
    diagnostics: list[Diagnostic] = []
    for jav_file in discover_jav_files(target):
        diagnostics.extend(analyze_file(jav_file))
    return diagnostics
