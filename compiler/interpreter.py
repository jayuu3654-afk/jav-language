"""Tree-walking AST interpreter for the JAV programming language.

Does NOT use Python's eval() or exec() anywhere.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any, Callable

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
    Node,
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
from compiler.errors import (
    JavAssertionError,
    JavError,
    JavImportError,
    JavIndexError,
    JavRuntimeError,
    JavTypeError,
    JavZeroDivisionError,
)
from compiler.lexer import Lexer
from compiler.parser import Parser
from compiler.runtime import (
    Environment,
    JavFunction,
    JavModule,
    JavNativeFunction,
    ReturnSignal,
    SkipSignal,
    StopSignal,
    format_value,
    is_number,
    is_truthy,
    jav_type_name,
    validate_dict_key,
    values_equal,
)
from standard_library import create_builtins, get_stdlib_module
from typechecker.types import check_value_type, normalize_type_name

MAX_CALL_DEPTH = 200


class Interpreter:
    """Executes a JAV AST inside a lexical runtime environment."""

    def __init__(
        self,
        *,
        output_fn: Callable[[str], None] = print,
        input_fn: Callable[[str], str] = input,
        search_paths: list[Path] | None = None,
        sandbox_root: Path | None = None,
    ) -> None:
        self.output_fn = output_fn
        self.input_fn = input_fn
        self.search_paths = list(search_paths or [])
        self.sandbox_root = (sandbox_root or Path.cwd()).resolve()
        self.global_env = Environment()
        self.current_env = self.global_env
        self.current_filename = "<stdin>"
        self.current_source_lines: list[str] = []
        self._call_depth = 0
        self._module_cache: dict[str, JavModule] = {}
        self._loading_modules: set[str] = set()
        self._install_builtins()

    def _install_builtins(self) -> None:
        for name, fn in create_builtins(self.input_fn).items():
            self.global_env.define(name, fn)

    # ------------------------------------------------------------------
    # Public execution entry points
    # ------------------------------------------------------------------

    def run_source(
        self,
        source: str,
        *,
        filename: str = "<stdin>",
        return_last: bool = False,
    ) -> Any:
        """Lex, parse, and execute JAV source text."""
        source_lines = source.splitlines()
        tokens = Lexer(source, filename=filename).tokenize()
        program = Parser(tokens, filename=filename, source_lines=source_lines).parse()
        return self.execute(
            program,
            filename=filename,
            source_lines=source_lines,
            return_last=return_last,
        )

    def execute(
        self,
        program: Program,
        *,
        filename: str = "<stdin>",
        source_lines: list[str] | None = None,
        return_last: bool = False,
    ) -> Any:
        """Execute a parsed Program AST node."""
        prev_filename = self.current_filename
        prev_lines = self.current_source_lines
        self.current_filename = filename
        self.current_source_lines = source_lines if source_lines is not None else []

        last_value: Any = None
        try:
            for stmt in program.statements:
                last_value = self._exec_stmt(stmt)
        except StopSignal:
            raise JavRuntimeError(
                "'stop' can only be used inside a loop.",
                filename=self.current_filename,
                suggestion="Place 'stop' inside a 'repeat', 'while', or 'for' loop.",
            )
        except SkipSignal:
            raise JavRuntimeError(
                "'skip' can only be used inside a loop.",
                filename=self.current_filename,
                suggestion="Place 'skip' inside a 'repeat', 'while', or 'for' loop.",
            )
        except ReturnSignal:
            raise JavRuntimeError(
                "'return' can only be used inside a function.",
                filename=self.current_filename,
                suggestion="Move 'return' inside a 'function ... end' block.",
            )
        finally:
            self.current_filename = prev_filename
            self.current_source_lines = prev_lines

        return last_value if return_last else None

    # ------------------------------------------------------------------
    # Statement execution
    # ------------------------------------------------------------------

    def _exec_stmt(self, stmt: Statement) -> Any:
        try:
            if isinstance(stmt, ShowStmt):
                rendered = " ".join(format_value(self._eval_expr(e)) for e in stmt.expressions)
                self.output_fn(rendered)
                return None

            if isinstance(stmt, SetStmt):
                value = self._eval_expr(stmt.value)
                self._assign_target(stmt.target, value, type_annotation=stmt.type_annotation, node=stmt)
                return None

            if isinstance(stmt, IfStmt):
                if is_truthy(self._eval_expr(stmt.condition)):
                    return self._exec_block(stmt.then_body)
                for branch in stmt.elif_branches:
                    if is_truthy(self._eval_expr(branch.condition)):
                        return self._exec_block(branch.body)
                if stmt.else_body:
                    return self._exec_block(stmt.else_body)
                return None

            if isinstance(stmt, RepeatStmt):
                count = self._eval_expr(stmt.count)
                if not isinstance(count, int) or isinstance(count, bool):
                    raise JavTypeError(
                        f"Repeat count must be a whole number, got {jav_type_name(count)}.",
                        suggestion="Example: repeat 5 times",
                    )
                if count < 0:
                    raise JavRuntimeError(
                        f"Repeat count cannot be negative ({count}).",
                        suggestion="Use 0 or a positive whole number.",
                    )
                for _ in range(count):
                    try:
                        self._exec_block(stmt.body)
                    except SkipSignal:
                        continue
                    except StopSignal:
                        break
                return None

            if isinstance(stmt, WhileStmt):
                while is_truthy(self._eval_expr(stmt.condition)):
                    try:
                        self._exec_block(stmt.body)
                    except SkipSignal:
                        continue
                    except StopSignal:
                        break
                return None

            if isinstance(stmt, ForEachStmt):
                iterable = self._eval_expr(stmt.iterable)
                if isinstance(iterable, (list, str)):
                    items = list(iterable)
                elif isinstance(iterable, dict):
                    items = list(iterable.keys())
                else:
                    raise JavTypeError(
                        f"Cannot loop over {jav_type_name(iterable)}.",
                        suggestion="Use a list, dictionary, or text value in a 'for each' loop.",
                    )
                for item in items:
                    self.current_env.assign(stmt.variable, item)
                    try:
                        self._exec_block(stmt.body)
                    except SkipSignal:
                        continue
                    except StopSignal:
                        break
                return None

            if isinstance(stmt, FunctionStmt):
                norm_param_types = {
                    p: normalize_type_name(
                        t,
                        filename=self.current_filename,
                        line=stmt.line,
                        column=stmt.column,
                    )
                    for p, t in (stmt.param_types or {}).items()
                }
                norm_return_type = (
                    normalize_type_name(
                        stmt.return_type,
                        filename=self.current_filename,
                        line=stmt.line,
                        column=stmt.column,
                    )
                    if stmt.return_type is not None
                    else None
                )
                fn = JavFunction(
                    name=stmt.name,
                    params=stmt.params,
                    body=stmt.body,
                    closure=self.current_env,
                    filename=self.current_filename,
                    source_lines=self.current_source_lines,
                    param_types=norm_param_types,
                    return_type=norm_return_type,
                )
                self.current_env.define(stmt.name, fn)
                return None

            if isinstance(stmt, ReturnStmt):
                value = self._eval_expr(stmt.value) if stmt.value is not None else None
                raise ReturnSignal(value)

            if isinstance(stmt, StopStmt):
                raise StopSignal()

            if isinstance(stmt, SkipStmt):
                raise SkipSignal()

            if isinstance(stmt, ImportStmt):
                self._exec_import(stmt)
                return None

            if isinstance(stmt, TryStmt):
                try:
                    return self._exec_block(stmt.try_body)
                except JavError as err:
                    if stmt.error_name is not None:
                        self.current_env.assign(stmt.error_name, err.message)
                    return self._exec_block(stmt.catch_body)

            if isinstance(stmt, FailStmt):
                msg = format_value(self._eval_expr(stmt.message))
                raise JavRuntimeError(msg)

            if isinstance(stmt, TestStmt):
                # Test blocks are executed by the native `jav test` runner, skipped during `jav run`.
                return None

            if isinstance(stmt, ExpectStmt):
                self._exec_expect(stmt)
                return None

            if isinstance(stmt, ExprStmt):
                expr = stmt.expression
                value = self._eval_expr(expr)
                # Convenience: calling a zero-argument user function as a bare statement (`say_hi`)
                if isinstance(expr, (Identifier, MemberExpr)) and isinstance(value, JavFunction) and len(value.params) == 0:
                    return self._call_function(value, [], expr)
                return value

            raise JavRuntimeError(f"Unsupported statement node: {type(stmt).__name__}")
        except JavError as err:
            err.attach_context(
                filename=self.current_filename,
                line=stmt.line,
                column=stmt.column,
                source_lines=self.current_source_lines,
            )
            raise

    def _exec_block(self, statements: list[Statement]) -> Any:
        last_value: Any = None
        for stmt in statements:
            last_value = self._exec_stmt(stmt)
        return last_value

    def _exec_expect(self, stmt: ExpectStmt) -> None:
        actual = self._eval_expr(stmt.actual)
        matcher = stmt.matcher

        if matcher == "to_be_true":
            if actual is not True:
                raise JavAssertionError(
                    f"Expected true, got {format_value(actual, nested=True)}.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                )
            return
        if matcher == "to_be_false":
            if actual is not False:
                raise JavAssertionError(
                    f"Expected false, got {format_value(actual, nested=True)}.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                )
            return
        if matcher in ("to_be_none", "to_be_nothing"):
            if actual is not None:
                raise JavAssertionError(
                    f"Expected nothing, got {format_value(actual, nested=True)}.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                )
            return

        assert stmt.expected is not None
        expected = self._eval_expr(stmt.expected)

        if matcher in ("to_equal", "to_be"):
            if not values_equal(actual, expected):
                raise JavAssertionError(
                    f"Expected {format_value(expected, nested=True)}, got {format_value(actual, nested=True)}.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                )
            return
        if matcher == "to_not_equal":
            if values_equal(actual, expected):
                raise JavAssertionError(
                    f"Expected value not to equal {format_value(expected, nested=True)}, but it did.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                )
            return
        if matcher == "to_contain":
            if not self._eval_contains(actual, expected):
                raise JavAssertionError(
                    f"Expected {format_value(actual, nested=True)} to contain {format_value(expected, nested=True)}.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                )
            return
        if matcher == "to_be_above":
            if not ((is_number(actual) and is_number(expected)) and actual > expected):
                raise JavAssertionError(
                    f"Expected {format_value(actual, nested=True)} to be above {format_value(expected, nested=True)}.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                )
            return
        if matcher == "to_be_below":
            if not ((is_number(actual) and is_number(expected)) and actual < expected):
                raise JavAssertionError(
                    f"Expected {format_value(actual, nested=True)} to be below {format_value(expected, nested=True)}.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                )
            return

        raise JavRuntimeError(f"Unknown assertion matcher: '{matcher}'.")

    def _assign_target(
        self,
        target: Identifier | IndexExpr | MemberExpr,
        value: Any,
        *,
        type_annotation: str | None = None,
        node: Node | None = None,
    ) -> None:
        if isinstance(target, Identifier):
            if type_annotation is not None:
                norm_type = normalize_type_name(
                    type_annotation,
                    filename=self.current_filename,
                    line=node.line if node else None,
                    column=node.column if node else None,
                )
                check_value_type(
                    value,
                    norm_type,
                    context=f"variable '{target.name}'",
                    filename=self.current_filename,
                    line=node.line if node else None,
                    column=node.column if node else None,
                )
                self.current_env.define(target.name, value, declared_type=norm_type)
                return

            existing_type = self.current_env.get_declared_type(target.name)
            if existing_type is not None:
                check_value_type(
                    value,
                    existing_type,
                    context=f"variable '{target.name}'",
                    filename=self.current_filename,
                    line=node.line if node else None,
                    column=node.column if node else None,
                )
            self.current_env.assign(target.name, value)
            return

        if isinstance(target, IndexExpr):
            container = self._eval_expr(target.target)
            index = self._eval_expr(target.index)
            if isinstance(container, list):
                if not isinstance(index, int) or isinstance(index, bool):
                    raise JavTypeError(
                        "List index must be a whole number.",
                        suggestion="Example: set items[0] to \"apple\"",
                    )
                if index < -len(container) or index >= len(container):
                    raise JavIndexError(
                        f"List index {index} is out of range for length {len(container)}.",
                        suggestion=f"Use an index between 0 and {max(0, len(container) - 1)}.",
                    )
                container[index] = value
                return
            if isinstance(container, dict):
                validate_dict_key(index)
                container[index] = value
                return
            raise JavTypeError(
                f"Cannot assign by index on {jav_type_name(container)}.",
                suggestion="Index assignment works on lists and dictionaries.",
            )

        if isinstance(target, MemberExpr):
            container = self._eval_expr(target.target)
            if isinstance(container, dict):
                container[target.name] = value
                return
            if isinstance(container, JavModule):
                if target.name not in container.exports:
                    raise JavRuntimeError(
                        f"Module '{container.name}' has no member '{target.name}'.",
                        suggestion=f"Available in {container.name}: {', '.join(sorted(container.exports.keys()))}",
                    )
                container.exports[target.name] = value
                if container.env is not None:
                    container.env.values[target.name] = value
                return
            raise JavTypeError(
                f"Cannot set field '{target.name}' on {jav_type_name(container)}.",
                suggestion="Dot assignment works on dictionaries and modules, e.g.: set person.age to 20",
            )

    # ------------------------------------------------------------------
    # Module importing
    # ------------------------------------------------------------------

    def _exec_import(self, stmt: ImportStmt) -> None:
        target = stmt.target

        # 1. Check built-in standard library modules first (when not a quoted file path)
        if not stmt.is_path:
            stdlib_mod = get_stdlib_module(target, sandbox_root=self.sandbox_root)
            if stdlib_mod is not None:
                bind_name = stmt.alias or target
                self.current_env.define(bind_name, stdlib_mod)
                return

        # 2. Resolve .jav file path
        file_path = self._resolve_module_path(target, stmt)
        cache_key = str(file_path.resolve())

        if cache_key in self._module_cache:
            module = self._module_cache[cache_key]
        else:
            if cache_key in self._loading_modules:
                raise JavImportError(
                    f"Circular import detected while loading '{target}'.",
                    filename=self.current_filename,
                    line=stmt.line,
                    column=stmt.column,
                    suggestion="Move shared code into a third module so files don't import each other in a loop.",
                )
            module = self._load_jav_module(file_path, target)
            self._module_cache[cache_key] = module

        bind_name = stmt.alias or (file_path.stem if stmt.is_path else target)
        self.current_env.define(bind_name, module)

    def _resolve_module_path(self, target: str, stmt: ImportStmt) -> Path:
        candidates: list[Path] = []
        rel_name = target if target.endswith(".jav") else f"{target}.jav"

        # Directory of currently running file
        if self.current_filename and self.current_filename != "<stdin>":
            current_dir = Path(self.current_filename).resolve().parent
            candidates.append(current_dir / target)
            candidates.append(current_dir / rel_name)

        # Explicitly configured search paths
        for sp in self.search_paths:
            candidates.append(sp / target)
            candidates.append(sp / rel_name)

        # Current working directory
        cwd = Path.cwd()
        candidates.append(cwd / target)
        candidates.append(cwd / rel_name)

        # Installed local packages in `jav_packages/<name>/`
        package_roots: list[Path] = [self.sandbox_root]
        if self.current_filename and self.current_filename != "<stdin>":
            package_roots.insert(0, Path(self.current_filename).resolve().parent)
        package_roots.append(Path.cwd())
        for root in package_roots:
            pkg_dir = root / "jav_packages" / target
            if pkg_dir.is_dir():
                entry_rel = "main.jav"
                for manifest_name in ("jav_package.toml", "jav.toml"):
                    manifest_path = pkg_dir / manifest_name
                    if manifest_path.is_file():
                        try:
                            meta = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
                            pkg_section = meta.get("package") or meta.get("project") or {}
                            if isinstance(pkg_section.get("entry"), str):
                                entry_rel = pkg_section["entry"]
                        except (OSError, tomllib.TOMLDecodeError):
                            pass
                        break
                entry_path = (pkg_dir / entry_rel).resolve()
                if entry_path.is_relative_to(pkg_dir.resolve()) and entry_path.is_file():
                    return entry_path

        for candidate in candidates:
            if candidate.is_file():
                return candidate

        raise JavImportError(
            f"Cannot find module: '{target}'",
            filename=self.current_filename,
            line=stmt.line,
            column=stmt.column,
            suggestion="Check the module name or file path. Built-in modules: math, text, random, time, files, json, http.",
        )

    def _load_jav_module(self, file_path: Path, display_name: str) -> JavModule:
        resolved = str(file_path.resolve())
        try:
            source = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as err:
            raise JavImportError(
                f"Cannot read module '{display_name}': {err}",
                filename=self.current_filename,
                suggestion="Make sure the module file is readable and saved as UTF-8 text.",
            )
        source_lines = source.splitlines()

        tokens = Lexer(source, filename=str(file_path)).tokenize()
        program = Parser(tokens, filename=str(file_path), source_lines=source_lines).parse()

        # Run module in an isolated environment inheriting builtins
        module_env = Environment()
        for b_name, b_fn in create_builtins(self.input_fn).items():
            module_env.define(b_name, b_fn)

        prev_env = self.current_env
        prev_file = self.current_filename
        prev_lines = self.current_source_lines

        self._loading_modules.add(resolved)
        self.current_env = module_env
        self.current_filename = str(file_path)
        self.current_source_lines = source_lines
        try:
            for s in program.statements:
                self._exec_stmt(s)
        finally:
            self._loading_modules.discard(resolved)
            self.current_env = prev_env
            self.current_filename = prev_file
            self.current_source_lines = prev_lines

        # Export everything defined in the module except built-in names
        builtin_names = set(create_builtins(self.input_fn).keys())
        exports = {
            k: v for k, v in module_env.values.items() if k not in builtin_names
        }
        return JavModule(name=file_path.stem or display_name, exports=exports, path=resolved, env=module_env)

    # ------------------------------------------------------------------
    # Expression evaluation
    # ------------------------------------------------------------------

    def _eval_expr(self, expr: Expr) -> Any:
        try:
            if isinstance(expr, LiteralExpr):
                return expr.value

            if isinstance(expr, Identifier):
                return self.current_env.get(
                    expr.name,
                    filename=self.current_filename,
                    line=expr.line,
                    column=expr.column,
                )

            if isinstance(expr, ListExpr):
                return [self._eval_expr(el) for el in expr.elements]

            if isinstance(expr, DictExpr):
                result: dict[Any, Any] = {}
                for entry in expr.entries:
                    key = self._eval_expr(entry.key)
                    validate_dict_key(key)
                    result[key] = self._eval_expr(entry.value)
                return result

            if isinstance(expr, AwaitExpr):
                val = self._eval_expr(expr.operand)
                if type(val).__name__ == "JavTask":
                    return val.future.result()
                if type(val).__name__ == "JavFuture":
                    return val.result()
                return val

            if isinstance(expr, UnaryExpr):
                operand = self._eval_expr(expr.operand)
                if expr.operator == "-":
                    if not is_number(operand):
                        raise JavTypeError(
                            f"Cannot negate a {jav_type_name(operand)}.",
                            suggestion="Use '-' only before numbers or decimals.",
                        )
                    return -operand
                if expr.operator == "not":
                    return not is_truthy(operand)
                raise JavRuntimeError(f"Unknown unary operator: {expr.operator}")

            if isinstance(expr, BinaryExpr):
                return self._eval_binary(expr)

            if isinstance(expr, CallExpr):
                callee = self._eval_expr(expr.callee)
                args = [self._eval_expr(a) for a in expr.arguments]
                return self._call_function(callee, args, expr)

            if isinstance(expr, IndexExpr):
                return self._eval_index(expr)

            if isinstance(expr, MemberExpr):
                return self._eval_member(expr)

            raise JavRuntimeError(f"Unsupported expression node: {type(expr).__name__}")
        except JavError as err:
            err.attach_context(
                filename=self.current_filename,
                line=expr.line,
                column=expr.column,
                source_lines=self.current_source_lines,
            )
            raise

    def _eval_binary(self, expr: BinaryExpr) -> Any:
        op = expr.operator

        # Short-circuit logical operators
        if op == "and":
            left = self._eval_expr(expr.left)
            if not is_truthy(left):
                return False
            return is_truthy(self._eval_expr(expr.right))

        if op == "or":
            left = self._eval_expr(expr.left)
            if is_truthy(left):
                return True
            return is_truthy(self._eval_expr(expr.right))

        left = self._eval_expr(expr.left)
        right = self._eval_expr(expr.right)

        # Arithmetic and string concatenation
        if op == "+":
            if is_number(left) and is_number(right):
                return left + right
            if isinstance(left, str) or isinstance(right, str):
                return format_value(left) + format_value(right)
            if isinstance(left, list) and isinstance(right, list):
                return left + right
            raise JavTypeError(
                f"Cannot add {jav_type_name(left)} and {jav_type_name(right)}.",
                suggestion="Use '+' for numbers, text concatenation, or combining two lists.",
            )

        if op == "-":
            if is_number(left) and is_number(right):
                return left - right
            raise JavTypeError(
                f"Cannot subtract {jav_type_name(right)} from {jav_type_name(left)}.",
                suggestion="Use '-' only with numbers and decimals.",
            )

        if op == "*":
            if is_number(left) and is_number(right):
                return left * right
            if isinstance(left, str) and isinstance(right, int) and not isinstance(right, bool):
                return left * right
            if isinstance(right, str) and isinstance(left, int) and not isinstance(left, bool):
                return right * left
            raise JavTypeError(
                f"Cannot multiply {jav_type_name(left)} and {jav_type_name(right)}.",
                suggestion="Use '*' with two numbers, or text with a whole number.",
            )

        if op == "/":
            if not (is_number(left) and is_number(right)):
                raise JavTypeError(
                    f"Cannot divide {jav_type_name(left)} by {jav_type_name(right)}.",
                    suggestion="Use '/' only with numbers and decimals.",
                )
            if right == 0:
                raise JavZeroDivisionError(
                    "Cannot divide by zero.",
                    suggestion="Check that the divisor is not 0 before dividing.",
                )
            return left / right

        if op == "%":
            if not (is_number(left) and is_number(right)):
                raise JavTypeError(
                    f"Cannot calculate remainder for {jav_type_name(left)} and {jav_type_name(right)}.",
                    suggestion="Use '%' only with numbers and decimals.",
                )
            if right == 0:
                raise JavZeroDivisionError(
                    "Cannot divide by zero when finding remainder.",
                    suggestion="Check that the divisor is not 0 before using '%'.",
                )
            return left % right

        if op == "**":
            if is_number(left) and is_number(right):
                try:
                    return left ** right
                except ZeroDivisionError:
                    raise JavZeroDivisionError(
                        "Cannot raise zero to a negative power.",
                        suggestion="Use a non-negative exponent when the base is 0.",
                    )
                except OverflowError:
                    raise JavRuntimeError(
                        "Number is too large to calculate.",
                        suggestion="Use smaller numbers in the exponent operation.",
                    )
            raise JavTypeError(
                f"Cannot raise {jav_type_name(left)} to the power of {jav_type_name(right)}.",
                suggestion="Use '**' only with numbers and decimals.",
            )

        # Equality
        if op == "==":
            return values_equal(left, right)
        if op == "!=":
            return not values_equal(left, right)

        # Ordering comparisons
        if op in ("<", "<=", ">", ">="):
            if (is_number(left) and is_number(right)) or (
                isinstance(left, str) and isinstance(right, str)
            ):
                if op == "<":
                    return left < right
                if op == "<=":
                    return left <= right
                if op == ">":
                    return left > right
                return left >= right
            raise JavTypeError(
                f"Cannot compare {jav_type_name(left)} with {jav_type_name(right)}.",
                suggestion="Compare two numbers or two text values.",
            )

        # Containment operators
        if op == "contains":
            return self._eval_contains(left, right)
        if op == "in":
            return self._eval_contains(right, left)
        if op == "not_in":
            return not self._eval_contains(right, left)

        raise JavRuntimeError(f"Unknown operator: {op}")

    def _eval_contains(self, container: Any, item: Any) -> bool:
        if isinstance(container, str):
            if not isinstance(item, str):
                raise JavTypeError(
                    f"Cannot check if text contains {jav_type_name(item)}.",
                    suggestion="Search text using another text value.",
                )
            return item in container
        if isinstance(container, list):
            return any(values_equal(el, item) for el in container)
        if isinstance(container, dict):
            validate_dict_key(item)
            return item in container
        raise JavTypeError(
            f"Cannot check membership inside {jav_type_name(container)}.",
            suggestion="Use 'contains' or 'in' with text, a list, or a dictionary.",
        )

    def _eval_index(self, expr: IndexExpr) -> Any:
        container = self._eval_expr(expr.target)
        index = self._eval_expr(expr.index)

        if isinstance(container, (list, str)):
            if not isinstance(index, int) or isinstance(index, bool):
                raise JavTypeError(
                    f"Index for {jav_type_name(container)} must be a whole number, got {jav_type_name(index)}.",
                    suggestion="Use a whole number like 0 or 1 inside [ ].",
                )
            if index < -len(container) or index >= len(container):
                raise JavIndexError(
                    f"Index {index} is out of range for length {len(container)}.",
                    suggestion=f"Use an index between 0 and {max(0, len(container) - 1)}.",
                )
            return container[index]

        if isinstance(container, dict):
            validate_dict_key(index)
            if index not in container:
                raise JavIndexError(
                    f"Key not found in dictionary: {format_value(index)}",
                    suggestion="Use has_key to check if a key exists before accessing it.",
                )
            return container[index]

        raise JavTypeError(
            f"Cannot index into {jav_type_name(container)}.",
            suggestion="Indexing works on lists, text, and dictionaries.",
        )

    def _eval_member(self, expr: MemberExpr) -> Any:
        target = self._eval_expr(expr.target)
        if isinstance(target, JavModule):
            if expr.name not in target.exports:
                raise JavRuntimeError(
                    f"Module '{target.name}' has no member '{expr.name}'.",
                    suggestion=f"Available in {target.name}: {', '.join(sorted(target.exports.keys()))}",
                )
            if target.env is not None and expr.name in target.env.values:
                return target.env.values[expr.name]
            return target.exports[expr.name]

        if isinstance(target, dict):
            if expr.name not in target:
                raise JavIndexError(
                    f"Key '{expr.name}' not found in dictionary.",
                    suggestion=f"Available keys: {', '.join(format_value(k) for k in target.keys())}",
                )
            return target[expr.name]

        raise JavTypeError(
            f"Cannot access '.{expr.name}' on {jav_type_name(target)}.",
            suggestion="Dot access works on modules and dictionaries.",
        )

    def _call_function(self, callee: Any, args: list[Any], node: Node) -> Any:
        if isinstance(callee, JavNativeFunction):
            if len(args) < callee.min_args:
                raise JavRuntimeError(
                    f"Function '{callee.name}' expects at least {callee.min_args} argument(s), got {len(args)}.",
                    suggestion=f"Call it like: {callee.name} with ...",
                )
            if callee.max_args is not None and len(args) > callee.max_args:
                raise JavRuntimeError(
                    f"Function '{callee.name}' expects at most {callee.max_args} argument(s), got {len(args)}.",
                    suggestion="Remove the extra argument(s).",
                )
            return callee.callback(*args)

        if isinstance(callee, JavFunction):
            expected = len(callee.params)
            if len(args) != expected:
                raise JavRuntimeError(
                    f"Function '{callee.name}' expects {expected} argument(s), got {len(args)}.",
                    suggestion=f"Pass exactly {expected} argument(s) to '{callee.name}'.",
                )
            if self._call_depth >= MAX_CALL_DEPTH:
                raise JavRuntimeError(
                    "Maximum function call depth reached (possible infinite recursion).",
                    suggestion="Check that your recursive function has a stopping condition.",
                )

            call_env = Environment(parent=callee.closure)
            for param_name, arg_value in zip(callee.params, args):
                expected_param_type = callee.param_types.get(param_name)
                if expected_param_type is not None:
                    check_value_type(
                        arg_value,
                        expected_param_type,
                        context=f"parameter '{param_name}' of function '{callee.name}'",
                        filename=self.current_filename,
                        line=node.line,
                        column=node.column,
                    )
                call_env.define(param_name, arg_value, declared_type=expected_param_type)

            prev_env = self.current_env
            prev_file = self.current_filename
            prev_lines = self.current_source_lines
            self.current_env = call_env
            self.current_filename = callee.filename
            self.current_source_lines = callee.source_lines
            self._call_depth += 1
            try:
                for stmt in callee.body:
                    self._exec_stmt(stmt)
            except ReturnSignal as ret:
                if callee.return_type is not None:
                    check_value_type(
                        ret.value,
                        callee.return_type,
                        context=f"return value of function '{callee.name}'",
                        filename=callee.filename,
                        line=node.line,
                        column=node.column,
                    )
                return ret.value
            except StopSignal:
                raise JavRuntimeError(
                    "'stop' can only be used inside a loop.",
                    suggestion="Place 'stop' inside a 'repeat', 'while', or 'for' loop.",
                )
            except SkipSignal:
                raise JavRuntimeError(
                    "'skip' can only be used inside a loop.",
                    suggestion="Place 'skip' inside a 'repeat', 'while', or 'for' loop.",
                )
            finally:
                self._call_depth -= 1
                self.current_env = prev_env
                self.current_filename = prev_file
                self.current_source_lines = prev_lines
            if callee.return_type is not None:
                check_value_type(
                    None,
                    callee.return_type,
                    context=f"return value of function '{callee.name}'",
                    filename=callee.filename,
                    line=node.line,
                    column=node.column,
                )
            return None

        raise JavTypeError(
            f"Cannot call a {jav_type_name(callee)} like a function.",
            line=node.line,
            column=node.column,
            suggestion="Make sure you are calling a declared function.",
        )
