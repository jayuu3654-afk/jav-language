"""AST-to-JAV-Bytecode compiler.

Compiles a JAV Program AST directly into portable `CodeObject` bytecode.
Never generates Python source code and never uses `eval()` or `exec()`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bytecode.code_object import CodeObject
from bytecode.constants import ConstantPool
from bytecode.instructions import UNARY_EXPECT_MATCHERS, Instruction, OpCode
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
from compiler.errors import JavRuntimeError, JavTypeError
from compiler.lexer import Lexer
from compiler.parser import Parser
from typechecker.types import normalize_type_name

_BINARY_OP_MAP: dict[str, OpCode] = {
    "+": OpCode.BINARY_ADD,
    "-": OpCode.BINARY_SUB,
    "*": OpCode.BINARY_MUL,
    "/": OpCode.BINARY_DIV,
    "%": OpCode.BINARY_MOD,
    "**": OpCode.BINARY_POW,
    "==": OpCode.COMPARE_EQ,
    "!=": OpCode.COMPARE_NEQ,
    "<": OpCode.COMPARE_LT,
    "<=": OpCode.COMPARE_LTE,
    ">": OpCode.COMPARE_GT,
    ">=": OpCode.COMPARE_GTE,
    "contains": OpCode.CONTAINS,
    "in": OpCode.IN_CONTAINER,
    "not_in": OpCode.NOT_IN_CONTAINER,
}


@dataclass
class _LoopContext:
    continue_target: int
    break_jumps: list[int]
    iter_depth: int  # 1 for `for each` (iterator stays on stack), 0 otherwise
    try_depth_at_entry: int


class BytecodeCompiler:
    """Compiles a JAV AST into a tree of `CodeObject` bytecode units."""

    def __init__(
        self,
        *,
        name: str = "<module>",
        filename: str = "<stdin>",
        source_lines: list[str] | None = None,
        params: list[str] | None = None,
        param_types: dict[str, str] | None = None,
        return_type: str | None = None,
        is_function: bool = False,
        is_async: bool = False,
        local_names: list[str] | None = None,
        use_fast_locals: bool = False,
    ) -> None:
        self.name = name
        self.filename = filename
        self.source_lines = list(source_lines or [])
        self.params = list(params or [])
        self.param_types = dict(param_types or {})
        self.return_type = return_type
        self.is_function = is_function
        self.is_async = is_async
        self.local_names = list(local_names or [])
        self._local_slots: dict[str, int] = {n: i for i, n in enumerate(self.local_names)}
        self._use_fast_locals = use_fast_locals
        self.constants = ConstantPool()
        self.instructions: list[Instruction] = []
        self._loops: list[_LoopContext] = []
        self._try_depth = 0
        self._temp_counter = 0

    def compile_program(self, program: Program) -> CodeObject:
        """Compile a root Program AST node into an executable module CodeObject."""
        for stmt in program.statements:
            self._compile_stmt(stmt)
        self._emit(OpCode.HALT, None, line=program.line, column=program.column)
        return self._build_code_object()

    def compile_function_body(self, body: list[Statement], *, end_line: int = 1, end_col: int = 1) -> CodeObject:
        """Compile a function body ending with an implicit `return nothing`."""
        for stmt in body:
            self._compile_stmt(stmt)
        none_idx = self.constants.add(None)
        self._emit(OpCode.LOAD_CONST, none_idx, line=end_line, column=end_col)
        self._emit(OpCode.RETURN_VALUE, None, line=end_line, column=end_col)
        return self._build_code_object()

    def _build_code_object(self) -> CodeObject:
        return CodeObject(
            name=self.name,
            filename=self.filename,
            constants=self.constants.items,
            instructions=self.instructions,
            params=self.params,
            param_types=self.param_types,
            return_type=self.return_type,
            is_function=self.is_function,
            is_async=self.is_async,
            local_names=self.local_names,
            source_lines=self.source_lines,
        )

    def _emit_load_var(self, name: str, line: int, col: int) -> None:
        if self._use_fast_locals and name in self._local_slots:
            self._emit(OpCode.LOAD_FAST, self._local_slots[name], line=line, column=col)
        else:
            self._emit(OpCode.LOAD_NAME, name, line=line, column=col)

    def _emit_store_var(self, name: str, line: int, col: int) -> None:
        if self._use_fast_locals and name in self._local_slots:
            self._emit(OpCode.STORE_FAST, self._local_slots[name], line=line, column=col)
        else:
            self._emit(OpCode.STORE_NAME, name, line=line, column=col)

    @staticmethod
    def _body_has_nested_function(stmts: list[Statement]) -> bool:
        for s in stmts:
            if isinstance(s, FunctionStmt):
                return True
            if isinstance(s, IfStmt):
                if BytecodeCompiler._body_has_nested_function(s.then_body):
                    return True
                for b in s.elif_branches:
                    if BytecodeCompiler._body_has_nested_function(b.body):
                        return True
                if BytecodeCompiler._body_has_nested_function(s.else_body):
                    return True
            elif isinstance(s, (RepeatStmt, WhileStmt, ForEachStmt, TestStmt)):
                if BytecodeCompiler._body_has_nested_function(s.body):
                    return True
            elif isinstance(s, TryStmt):
                if BytecodeCompiler._body_has_nested_function(s.try_body) or BytecodeCompiler._body_has_nested_function(s.catch_body):
                    return True
        return False

    @staticmethod
    def _collect_local_names(params: list[str], stmts: list[Statement]) -> list[str]:
        """Collect untyped local variable names suitable for O(1) indexed slots."""
        names: list[str] = list(params)
        seen = set(names)

        def _visit(body: list[Statement]) -> None:
            for s in body:
                if isinstance(s, SetStmt) and isinstance(s.target, Identifier) and s.type_annotation is None:
                    if s.target.name not in seen:
                        seen.add(s.target.name)
                        names.append(s.target.name)
                elif isinstance(s, ForEachStmt):
                    if s.variable not in seen:
                        seen.add(s.variable)
                        names.append(s.variable)
                    _visit(s.body)
                elif isinstance(s, (RepeatStmt, WhileStmt)):
                    _visit(s.body)
                elif isinstance(s, IfStmt):
                    _visit(s.then_body)
                    for b in s.elif_branches:
                        _visit(b.body)
                    _visit(s.else_body)
                elif isinstance(s, TryStmt):
                    if s.error_name and s.error_name not in seen:
                        seen.add(s.error_name)
                        names.append(s.error_name)
                    _visit(s.try_body)
                    _visit(s.catch_body)

        _visit(stmts)
        return names

    def _emit(self, opcode: OpCode, operand: Any = None, *, line: int = 1, column: int = 1) -> int:
        ip = len(self.instructions)
        self.instructions.append(Instruction(opcode=opcode, operand=operand, line=line, column=column))
        return ip

    def _patch(self, ip: int, target: int) -> None:
        old = self.instructions[ip]
        self.instructions[ip] = Instruction(opcode=old.opcode, operand=target, line=old.line, column=old.column)

    def _current_ip(self) -> int:
        return len(self.instructions)

    def _new_temp(self, prefix: str) -> str:
        self._temp_counter += 1
        # Leading null byte guarantees zero collision with any valid JAV identifier
        return f"\0{prefix}_{self._temp_counter}"

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _compile_stmt(self, stmt: Statement) -> None:
        line, col = stmt.line, stmt.column

        if isinstance(stmt, ShowStmt):
            for expr in stmt.expressions:
                self._compile_expr(expr)
            self._emit(OpCode.SHOW, len(stmt.expressions), line=line, column=col)
            return

        if isinstance(stmt, SetStmt):
            self._compile_expr(stmt.value)
            if isinstance(stmt.target, Identifier):
                if stmt.type_annotation is not None:
                    norm_type = normalize_type_name(
                        stmt.type_annotation,
                        filename=self.filename,
                        line=line,
                        column=col,
                    )
                    self._emit(OpCode.DEFINE_TYPED, (stmt.target.name, norm_type), line=line, column=col)
                else:
                    self._emit_store_var(stmt.target.name, line, col)
                return
            if isinstance(stmt.target, IndexExpr):
                self._compile_expr(stmt.target.target)
                self._compile_expr(stmt.target.index)
                self._emit(OpCode.SET_INDEX, None, line=line, column=col)
                return
            if isinstance(stmt.target, MemberExpr):
                self._compile_expr(stmt.target.target)
                self._emit(OpCode.SET_ATTR, stmt.target.name, line=line, column=col)
                return

        if isinstance(stmt, IfStmt):
            end_jumps: list[int] = []
            self._compile_expr(stmt.condition)
            next_jump = self._emit(OpCode.POP_JUMP_IF_FALSE, 0, line=stmt.condition.line, column=stmt.condition.column)
            for s in stmt.then_body:
                self._compile_stmt(s)
            end_jumps.append(self._emit(OpCode.JUMP, 0, line=line, column=col))
            self._patch(next_jump, self._current_ip())

            for branch in stmt.elif_branches:
                self._compile_expr(branch.condition)
                next_jump = self._emit(OpCode.POP_JUMP_IF_FALSE, 0, line=branch.line, column=branch.column)
                for s in branch.body:
                    self._compile_stmt(s)
                end_jumps.append(self._emit(OpCode.JUMP, 0, line=branch.line, column=branch.column))
                self._patch(next_jump, self._current_ip())

            for s in stmt.else_body:
                self._compile_stmt(s)

            end_ip = self._current_ip()
            for j in end_jumps:
                self._patch(j, end_ip)
            return

        if isinstance(stmt, RepeatStmt):
            count_var = self._new_temp("rep_n")
            idx_var = self._new_temp("rep_i")

            self._compile_expr(stmt.count)
            self._emit(OpCode.CHECK_REPEAT_COUNT, None, line=stmt.count.line, column=stmt.count.column)
            self._emit(OpCode.STORE_NAME, count_var, line=line, column=col)
            self._emit(OpCode.LOAD_CONST, self.constants.add(0), line=line, column=col)
            self._emit(OpCode.STORE_NAME, idx_var, line=line, column=col)

            cond_ip = self._current_ip()
            self._emit(OpCode.LOAD_NAME, idx_var, line=line, column=col)
            self._emit(OpCode.LOAD_NAME, count_var, line=line, column=col)
            self._emit(OpCode.COMPARE_LT, None, line=line, column=col)
            exit_jump = self._emit(OpCode.POP_JUMP_IF_FALSE, 0, line=line, column=col)

            # Jump target for `skip` goes to increment step (not cond_ip)
            # We patch `continue_target` below via placeholder NOP/jump pattern
            loop_ctx = _LoopContext(
                continue_target=-1,
                break_jumps=[],
                iter_depth=0,
                try_depth_at_entry=self._try_depth,
            )
            self._loops.append(loop_ctx)
            skip_jumps: list[int] = []
            # Record placeholder jumps by using negative? Better: compile body directly after saving inc target!
            # We use a tiny backpatch list for `skip` inside repeat loops via a dedicated attribute.
            self._pending_skip_stack.append(skip_jumps)
            try:
                for s in stmt.body:
                    self._compile_stmt(s)
            finally:
                self._pending_skip_stack.pop()
                self._loops.pop()

            inc_ip = self._current_ip()
            for sj in skip_jumps:
                self._patch(sj, inc_ip)
            self._emit(OpCode.LOAD_NAME, idx_var, line=line, column=col)
            self._emit(OpCode.LOAD_CONST, self.constants.add(1), line=line, column=col)
            self._emit(OpCode.BINARY_ADD, None, line=line, column=col)
            self._emit(OpCode.STORE_NAME, idx_var, line=line, column=col)
            self._emit(OpCode.JUMP, cond_ip, line=line, column=col)

            end_ip = self._current_ip()
            self._patch(exit_jump, end_ip)
            for bj in loop_ctx.break_jumps:
                self._patch(bj, end_ip)
            return

        if isinstance(stmt, WhileStmt):
            cond_ip = self._current_ip()
            self._compile_expr(stmt.condition)
            exit_jump = self._emit(OpCode.POP_JUMP_IF_FALSE, 0, line=stmt.condition.line, column=stmt.condition.column)

            loop_ctx = _LoopContext(
                continue_target=cond_ip,
                break_jumps=[],
                iter_depth=0,
                try_depth_at_entry=self._try_depth,
            )
            self._loops.append(loop_ctx)
            self._pending_skip_stack.append(None)
            try:
                for s in stmt.body:
                    self._compile_stmt(s)
            finally:
                self._pending_skip_stack.pop()
                self._loops.pop()

            self._emit(OpCode.JUMP, cond_ip, line=line, column=col)
            end_ip = self._current_ip()
            self._patch(exit_jump, end_ip)
            for bj in loop_ctx.break_jumps:
                self._patch(bj, end_ip)
            return

        if isinstance(stmt, ForEachStmt):
            self._compile_expr(stmt.iterable)
            self._emit(OpCode.MAKE_ITER, None, line=stmt.iterable.line, column=stmt.iterable.column)
            iter_ip = self._emit(OpCode.FOR_ITER, 0, line=line, column=col)
            self._emit(OpCode.STORE_NAME, stmt.variable, line=line, column=col)

            loop_ctx = _LoopContext(
                continue_target=iter_ip,
                break_jumps=[],
                iter_depth=1,
                try_depth_at_entry=self._try_depth,
            )
            self._loops.append(loop_ctx)
            self._pending_skip_stack.append(None)
            try:
                for s in stmt.body:
                    self._compile_stmt(s)
            finally:
                self._pending_skip_stack.pop()
                self._loops.pop()

            self._emit(OpCode.JUMP, iter_ip, line=line, column=col)
            end_ip = self._current_ip()
            self._patch(iter_ip, end_ip)
            for bj in loop_ctx.break_jumps:
                self._patch(bj, end_ip)
            return

        if isinstance(stmt, StopStmt):
            if not self._loops:
                raise JavRuntimeError(
                    "'stop' can only be used inside a loop.",
                    filename=self.filename,
                    line=line,
                    column=col,
                    suggestion="Place 'stop' inside a 'repeat', 'while', or 'for' loop.",
                )
            loop = self._loops[-1]
            # Unwind any `try` handlers opened inside the current loop
            for _ in range(self._try_depth - loop.try_depth_at_entry):
                self._emit(OpCode.POP_TRY, None, line=line, column=col)
            # Clean up active `for each` iterator on the operand stack
            for _ in range(loop.iter_depth):
                self._emit(OpCode.POP_TOP, None, line=line, column=col)
            loop.break_jumps.append(self._emit(OpCode.JUMP, 0, line=line, column=col))
            return

        if isinstance(stmt, SkipStmt):
            if not self._loops:
                raise JavRuntimeError(
                    "'skip' can only be used inside a loop.",
                    filename=self.filename,
                    line=line,
                    column=col,
                    suggestion="Place 'skip' inside a 'repeat', 'while', or 'for' loop.",
                )
            loop = self._loops[-1]
            for _ in range(self._try_depth - loop.try_depth_at_entry):
                self._emit(OpCode.POP_TRY, None, line=line, column=col)
            skip_list = self._pending_skip_stack[-1] if self._pending_skip_stack else None
            if skip_list is not None:
                skip_list.append(self._emit(OpCode.JUMP, 0, line=line, column=col))
            else:
                self._emit(OpCode.JUMP, loop.continue_target, line=line, column=col)
            return

        if isinstance(stmt, FunctionStmt):
            norm_param_types = {
                p: normalize_type_name(t, filename=self.filename, line=line, column=col)
                for p, t in (stmt.param_types or {}).items()
            }
            norm_ret = (
                normalize_type_name(stmt.return_type, filename=self.filename, line=line, column=col)
                if stmt.return_type is not None
                else None
            )
            # Promote top-level leaf functions (no nested closures) to fast indexed local slots!
            # Nested functions (`self.is_function == True`) stay on LOAD_NAME/STORE_NAME so
            # captured mutable variables share state identically with Interpreter & Native.
            has_nested = self._body_has_nested_function(stmt.body)
            use_fast = (
                not self.is_function
                and not has_nested
                and not norm_param_types
                and not any(isinstance(s, SetStmt) and s.type_annotation is not None for s in stmt.body)
            )
            local_names = self._collect_local_names(stmt.params, stmt.body) if use_fast else []
            fn_compiler = BytecodeCompiler(
                name=stmt.name,
                filename=self.filename,
                source_lines=self.source_lines,
                params=stmt.params,
                param_types=norm_param_types,
                return_type=norm_ret,
                is_function=True,
                is_async=stmt.is_async,
                local_names=local_names,
                use_fast_locals=use_fast,
            )
            fn_code = fn_compiler.compile_function_body(stmt.body, end_line=line, end_col=col)
            const_idx = self.constants.add(fn_code)
            make_op = OpCode.MAKE_ASYNC_FUNCTION if stmt.is_async else OpCode.MAKE_FUNCTION
            self._emit(make_op, const_idx, line=line, column=col)
            self._emit_store_var(stmt.name, line, col)
            return

        if isinstance(stmt, ReturnStmt):
            if not self.is_function:
                raise JavRuntimeError(
                    "'return' can only be used inside a function.",
                    filename=self.filename,
                    line=line,
                    column=col,
                    suggestion="Move 'return' inside a 'function ... end' block.",
                )
            if stmt.value is not None:
                self._compile_expr(stmt.value)
            else:
                self._emit(OpCode.LOAD_CONST, self.constants.add(None), line=line, column=col)
            self._emit(OpCode.RETURN_VALUE, None, line=line, column=col)
            return

        if isinstance(stmt, ImportStmt):
            self._emit(OpCode.IMPORT_MODULE, (stmt.target, stmt.is_path, stmt.alias), line=line, column=col)
            return

        if isinstance(stmt, TryStmt):
            setup_ip = self._emit(OpCode.SETUP_TRY, 0, line=line, column=col)
            self._try_depth += 1
            try:
                for s in stmt.try_body:
                    self._compile_stmt(s)
            finally:
                self._try_depth -= 1
            self._emit(OpCode.POP_TRY, None, line=line, column=col)
            end_jump = self._emit(OpCode.JUMP, 0, line=line, column=col)

            handler_ip = self._current_ip()
            self._patch(setup_ip, handler_ip)
            if stmt.error_name is not None:
                self._emit(OpCode.STORE_NAME, stmt.error_name, line=line, column=col)
            else:
                self._emit(OpCode.POP_TOP, None, line=line, column=col)
            for s in stmt.catch_body:
                self._compile_stmt(s)
            self._patch(end_jump, self._current_ip())
            return

        if isinstance(stmt, FailStmt):
            self._compile_expr(stmt.message)
            self._emit(OpCode.RAISE_ERROR, None, line=line, column=col)
            return

        if isinstance(stmt, TestStmt):
            # Test blocks are skipped during normal program execution
            return

        if isinstance(stmt, ExpectStmt):
            self._compile_expr(stmt.actual)
            if stmt.matcher not in UNARY_EXPECT_MATCHERS:
                assert stmt.expected is not None
                self._compile_expr(stmt.expected)
            self._emit(OpCode.EXPECT_ASSERT, stmt.matcher, line=line, column=col)
            return

        if isinstance(stmt, ExprStmt):
            self._compile_expr(stmt.expression)
            if isinstance(stmt.expression, (Identifier, MemberExpr)):
                self._emit(OpCode.CALL_IF_ZERO_ARG, None, line=line, column=col)
            self._emit(OpCode.POP_TOP, None, line=line, column=col)
            return

        raise JavRuntimeError(f"Unsupported AST statement for bytecode compiler: {type(stmt).__name__}")

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def _compile_expr(self, expr: Expr) -> None:
        line, col = expr.line, expr.column

        if isinstance(expr, LiteralExpr):
            idx = self.constants.add(expr.value)
            self._emit(OpCode.LOAD_CONST, idx, line=line, column=col)
            return

        if isinstance(expr, Identifier):
            self._emit_load_var(expr.name, line, col)
            return

        if isinstance(expr, ListExpr):
            for el in expr.elements:
                self._compile_expr(el)
            self._emit(OpCode.BUILD_LIST, len(expr.elements), line=line, column=col)
            return

        if isinstance(expr, DictExpr):
            for entry in expr.entries:
                self._compile_expr(entry.key)
                self._compile_expr(entry.value)
            self._emit(OpCode.BUILD_DICT, len(expr.entries), line=line, column=col)
            return

        if isinstance(expr, AwaitExpr):
            self._compile_expr(expr.operand)
            self._emit(OpCode.AWAIT_VALUE, None, line=line, column=col)
            return

        if isinstance(expr, UnaryExpr):
            self._compile_expr(expr.operand)
            if expr.operator == "-":
                self._emit(OpCode.UNARY_NEG, None, line=line, column=col)
                return
            if expr.operator == "not":
                self._emit(OpCode.UNARY_NOT, None, line=line, column=col)
                return
            raise JavRuntimeError(f"Unknown unary operator: {expr.operator}")

        if isinstance(expr, BinaryExpr):
            if expr.operator == "and":
                self._compile_expr(expr.left)
                j_false = self._emit(OpCode.POP_JUMP_IF_FALSE, 0, line=line, column=col)
                self._compile_expr(expr.right)
                self._emit(OpCode.TO_BOOL, None, line=line, column=col)
                j_end = self._emit(OpCode.JUMP, 0, line=line, column=col)
                self._patch(j_false, self._current_ip())
                self._emit(OpCode.LOAD_CONST, self.constants.add(False), line=line, column=col)
                self._patch(j_end, self._current_ip())
                return

            if expr.operator == "or":
                self._compile_expr(expr.left)
                j_true = self._emit(OpCode.POP_JUMP_IF_TRUE, 0, line=line, column=col)
                self._compile_expr(expr.right)
                self._emit(OpCode.TO_BOOL, None, line=line, column=col)
                j_end = self._emit(OpCode.JUMP, 0, line=line, column=col)
                self._patch(j_true, self._current_ip())
                self._emit(OpCode.LOAD_CONST, self.constants.add(True), line=line, column=col)
                self._patch(j_end, self._current_ip())
                return

            self._compile_expr(expr.left)
            self._compile_expr(expr.right)
            opcode = _BINARY_OP_MAP.get(expr.operator)
            if opcode is None:
                raise JavRuntimeError(f"Unknown binary operator: {expr.operator}")
            self._emit(opcode, None, line=line, column=col)
            return

        if isinstance(expr, CallExpr):
            self._compile_expr(expr.callee)
            for arg in expr.arguments:
                self._compile_expr(arg)
            self._emit(OpCode.CALL_FUNCTION, len(expr.arguments), line=line, column=col)
            return

        if isinstance(expr, IndexExpr):
            self._compile_expr(expr.target)
            self._compile_expr(expr.index)
            self._emit(OpCode.GET_INDEX, None, line=line, column=col)
            return

        if isinstance(expr, MemberExpr):
            self._compile_expr(expr.target)
            self._emit(OpCode.GET_ATTR, expr.name, line=line, column=col)
            return

        raise JavTypeError(f"Unsupported AST expression for bytecode compiler: {type(expr).__name__}")

    @property
    def _pending_skip_stack(self) -> list[list[int] | None]:
        if not hasattr(self, "_skip_stack"):
            self._skip_stack: list[list[int] | None] = []
        return self._skip_stack


def compile_source(source: str, *, filename: str = "<stdin>", optimize: bool = False) -> CodeObject:
    """Lex, parse, and compile JAV source text into a `CodeObject`."""
    source_lines = source.splitlines()
    tokens = Lexer(source, filename=filename).tokenize()
    program = Parser(tokens, filename=filename, source_lines=source_lines).parse()
    code = BytecodeCompiler(
        name="<module>",
        filename=filename,
        source_lines=source_lines,
    ).compile_program(program)
    if optimize:
        from bytecode.optimizer import optimize_code_object

        return optimize_code_object(code)
    return code


def compile_file(path: Path, *, optimize: bool = False) -> CodeObject:
    """Read and compile a `.jav` source file into a `CodeObject`."""
    source = path.read_text(encoding="utf-8")
    return compile_source(source, filename=str(path), optimize=optimize)
