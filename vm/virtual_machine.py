"""Stack-based Virtual Machine executing verified JAV bytecode (`JBC v1`).

Completely independent of the tree-walking interpreter — does NOT generate
Python code and does NOT call Python `eval()` or `exec()`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from bytecode.code_object import CodeObject
from bytecode.compiler import compile_source
from bytecode.instructions import UNARY_EXPECT_MATCHERS, OpCode
from bytecode.verifier import verify_code_object
from compiler.errors import JavError, JavImportError, JavRuntimeError, JavTypeError
from compiler.runtime import (
    JavModule,
    JavNativeFunction,
    format_value,
    is_number,
    is_truthy,
    jav_type_name,
    validate_dict_key,
)
from typechecker.types import check_value_type
from vm.exceptions import attach_vm_context, format_vm_stack_trace
from vm.execution import (
    exec_binary_op,
    exec_expect,
    exec_get_attr,
    exec_get_index,
    exec_set_attr,
    exec_set_index,
)
from vm.frames import CallFrame, ExceptionHandler
from vm.memory import JavClosure, JavIterator, Scope
from vm.runtime_bridge import RuntimeBridge
from vm.stack import OperandStack

MAX_CALL_DEPTH = 200

_BINARY_OPCODES = frozenset(
    {
        OpCode.BINARY_ADD,
        OpCode.BINARY_SUB,
        OpCode.BINARY_MUL,
        OpCode.BINARY_DIV,
        OpCode.BINARY_MOD,
        OpCode.BINARY_POW,
        OpCode.COMPARE_EQ,
        OpCode.COMPARE_NEQ,
        OpCode.COMPARE_LT,
        OpCode.COMPARE_LTE,
        OpCode.COMPARE_GT,
        OpCode.COMPARE_GTE,
        OpCode.CONTAINS,
        OpCode.IN_CONTAINER,
        OpCode.NOT_IN_CONTAINER,
    }
)


class VirtualMachine:
    """Executes verified JAV `CodeObject` bytecode directly on an operand stack."""

    def __init__(
        self,
        *,
        output_fn: Callable[[str], None] = print,
        input_fn: Callable[[str], str] = input,
        search_paths: list[Path] | None = None,
        sandbox_root: Path | None = None,
    ) -> None:
        self.bridge = RuntimeBridge(
            output_fn=output_fn,
            input_fn=input_fn,
            search_paths=search_paths,
            sandbox_root=sandbox_root,
        )
        self.stack = OperandStack()
        self.frames: list[CallFrame] = []
        self.global_scope = Scope()
        for name, fn in self.bridge.create_builtins().items():
            self.global_scope.define(name, fn)
        self._module_cache: dict[str, JavModule] = {}
        self._loading_modules: set[str] = set()
        self.last_stack_trace: str | None = None

    def run_source(self, source: str, *, filename: str = "<stdin>") -> Any:
        """Compile JAV source to bytecode, verify it, and execute on the VM."""
        code = compile_source(source, filename=filename)
        return self.execute(code)

    def execute(self, code: CodeObject, *, scope: Scope | None = None, verify: bool = True) -> Any:
        """Verify and execute a compiled `CodeObject`."""
        if verify:
            verify_code_object(code)

        entry_scope = scope if scope is not None else self.global_scope
        self.frames = [CallFrame(code=code, scope=entry_scope, stop_on_return=True)]
        self.stack.clear()
        self.last_stack_trace = None
        return self._run_loop(target_depth=0)

    def _run_loop(self, *, target_depth: int) -> Any:
        """Fetch-decode-execute loop running until call depth drops to `target_depth`."""
        while len(self.frames) > target_depth:
            frame = self.frames[-1]
            ip = frame.ip
            instr = frame.code.instructions[ip]
            frame.ip = ip + 1
            op = instr.opcode
            operand = instr.operand

            try:
                if op == OpCode.NOP:
                    continue

                if op == OpCode.HALT:
                    self.frames.pop()
                    return None

                if op == OpCode.LOAD_CONST:
                    self.stack.push(frame.code.constants[operand])
                    continue

                if op == OpCode.POP_TOP:
                    self.stack.pop()
                    continue

                if op == OpCode.DUP_TOP:
                    self.stack.push(self.stack.peek())
                    continue

                if op == OpCode.TO_BOOL:
                    self.stack.push(is_truthy(self.stack.pop()))
                    continue

                if op == OpCode.LOAD_NAME:
                    val = frame.scope.load(
                        operand,
                        filename=frame.code.filename,
                        line=instr.line,
                        column=instr.column,
                    )
                    self.stack.push(val)
                    continue

                if op == OpCode.STORE_NAME:
                    value = self.stack.pop()
                    declared = frame.scope.get_declared_type(operand)
                    if declared is not None:
                        check_value_type(
                            value,
                            declared,
                            context=f"variable '{operand}'",
                            filename=frame.code.filename,
                            line=instr.line,
                            column=instr.column,
                        )
                    frame.scope.store(operand, value)
                    continue

                if op == OpCode.DEFINE_TYPED:
                    var_name, type_name = operand
                    value = self.stack.pop()
                    check_value_type(
                        value,
                        type_name,
                        context=f"variable '{var_name}'",
                        filename=frame.code.filename,
                        line=instr.line,
                        column=instr.column,
                    )
                    frame.scope.define(var_name, value, declared_type=type_name)
                    continue

                if op in _BINARY_OPCODES:
                    right = self.stack.pop()
                    left = self.stack.pop()
                    self.stack.push(exec_binary_op(op, left, right))
                    continue

                if op == OpCode.UNARY_NEG:
                    val = self.stack.pop()
                    if not is_number(val):
                        raise JavTypeError(
                            f"Cannot negate a {jav_type_name(val)}.",
                            suggestion="Use '-' only before numbers or decimals.",
                        )
                    self.stack.push(-val)
                    continue

                if op == OpCode.UNARY_NOT:
                    self.stack.push(not is_truthy(self.stack.pop()))
                    continue

                if op == OpCode.JUMP:
                    frame.ip = operand
                    continue

                if op == OpCode.POP_JUMP_IF_FALSE:
                    if not is_truthy(self.stack.pop()):
                        frame.ip = operand
                    continue

                if op == OpCode.POP_JUMP_IF_TRUE:
                    if is_truthy(self.stack.pop()):
                        frame.ip = operand
                    continue

                if op == OpCode.BUILD_LIST:
                    self.stack.push(self.stack.pop_many(operand))
                    continue

                if op == OpCode.BUILD_DICT:
                    raw_pairs = self.stack.pop_many(operand * 2)
                    result: dict[Any, Any] = {}
                    for i in range(0, len(raw_pairs), 2):
                        k = raw_pairs[i]
                        v = raw_pairs[i + 1]
                        validate_dict_key(k)
                        result[k] = v
                    self.stack.push(result)
                    continue

                if op == OpCode.GET_INDEX:
                    index = self.stack.pop()
                    container = self.stack.pop()
                    self.stack.push(exec_get_index(container, index))
                    continue

                if op == OpCode.SET_INDEX:
                    index = self.stack.pop()
                    container = self.stack.pop()
                    value = self.stack.pop()
                    exec_set_index(container, index, value)
                    continue

                if op == OpCode.GET_ATTR:
                    target = self.stack.pop()
                    self.stack.push(exec_get_attr(target, operand))
                    continue

                if op == OpCode.SET_ATTR:
                    target = self.stack.pop()
                    value = self.stack.pop()
                    exec_set_attr(target, operand, value)
                    continue

                if op == OpCode.MAKE_FUNCTION:
                    fn_code = frame.code.constants[operand]
                    self.stack.push(JavClosure(code=fn_code, closure_scope=frame.scope))
                    continue

                if op == OpCode.CALL_FUNCTION:
                    args = self.stack.pop_many(operand)
                    callee = self.stack.pop()
                    self._invoke_callable(callee, args, call_frame=frame, ip=ip)
                    continue

                if op == OpCode.CALL_IF_ZERO_ARG:
                    val = self.stack.pop()
                    if isinstance(val, JavClosure) and len(val.code.params) == 0:
                        self._invoke_callable(val, [], call_frame=frame, ip=ip)
                    else:
                        self.stack.push(val)
                    continue

                if op == OpCode.RETURN_VALUE:
                    ret_val = self.stack.pop()
                    if frame.code.return_type is not None:
                        check_value_type(
                            ret_val,
                            frame.code.return_type,
                            context=f"return value of function '{frame.code.name}'",
                            filename=frame.code.filename,
                            line=instr.line,
                            column=instr.column,
                        )
                    self.frames.pop()
                    if frame.stop_on_return:
                        return ret_val
                    self.stack.push(ret_val)
                    continue

                if op == OpCode.MAKE_ITER:
                    iterable = self.stack.pop()
                    if isinstance(iterable, (list, str)):
                        items = list(iterable)
                    elif isinstance(iterable, dict):
                        items = list(iterable.keys())
                    else:
                        raise JavTypeError(
                            f"Cannot loop over {jav_type_name(iterable)}.",
                            suggestion="Use a list, dictionary, or text value in a 'for each' loop.",
                        )
                    self.stack.push(JavIterator(items))
                    continue

                if op == OpCode.FOR_ITER:
                    it = self.stack.peek()
                    if it.has_next():
                        self.stack.push(it.next_item())
                    else:
                        self.stack.pop()
                        frame.ip = operand
                    continue

                if op == OpCode.CHECK_REPEAT_COUNT:
                    count = self.stack.peek()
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
                    continue

                if op == OpCode.SHOW:
                    values = self.stack.pop_many(operand)
                    rendered = " ".join(format_value(v) for v in values)
                    self.bridge.output_fn(rendered)
                    continue

                if op == OpCode.SETUP_TRY:
                    frame.handlers.append(ExceptionHandler(handler_ip=operand, stack_depth=self.stack.depth()))
                    continue

                if op == OpCode.POP_TRY:
                    if frame.handlers:
                        frame.handlers.pop()
                    continue

                if op == OpCode.RAISE_ERROR:
                    msg = format_value(self.stack.pop())
                    raise JavRuntimeError(msg)

                if op == OpCode.IMPORT_MODULE:
                    target, is_path, alias = operand
                    self._exec_import(target, is_path=is_path, alias=alias, frame=frame, ip=ip)
                    continue

                if op == OpCode.EXPECT_ASSERT:
                    matcher = operand
                    if matcher in UNARY_EXPECT_MATCHERS:
                        actual = self.stack.pop()
                        exec_expect(matcher, actual)
                    else:
                        expected = self.stack.pop()
                        actual = self.stack.pop()
                        exec_expect(matcher, actual, expected)
                    continue

                raise JavRuntimeError(f"Unknown VM opcode: {op!r}")

            except JavError as err:
                attach_vm_context(err, frame, ip)
                trace_snapshot = list(self.frames)
                if self._dispatch_exception(err, target_depth=target_depth):
                    continue
                self.last_stack_trace = format_vm_stack_trace(trace_snapshot)
                raise

        return None

    def _invoke_callable(self, callee: Any, args: list[Any], *, call_frame: CallFrame, ip: int) -> None:
        instr = call_frame.code.instructions[ip]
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
            self.stack.push(callee.callback(*args))
            return

        if isinstance(callee, JavClosure):
            expected = len(callee.code.params)
            if len(args) != expected:
                raise JavRuntimeError(
                    f"Function '{callee.name}' expects {expected} argument(s), got {len(args)}.",
                    suggestion=f"Pass exactly {expected} argument(s) to '{callee.name}'.",
                )
            if len(self.frames) >= MAX_CALL_DEPTH:
                raise JavRuntimeError(
                    "Maximum function call depth reached (possible infinite recursion).",
                    suggestion="Check that your recursive function has a stopping condition.",
                )

            fn_scope = Scope(parent=callee.closure_scope)
            for param_name, arg_val in zip(callee.code.params, args):
                expected_t = callee.code.param_types.get(param_name)
                if expected_t is not None:
                    check_value_type(
                        arg_val,
                        expected_t,
                        context=f"parameter '{param_name}' of function '{callee.name}'",
                        filename=call_frame.code.filename,
                        line=instr.line,
                        column=instr.column,
                    )
                fn_scope.define(param_name, arg_val, declared_type=expected_t)

            self.frames.append(CallFrame(code=callee.code, scope=fn_scope, ip=0, stop_on_return=False))
            return

        raise JavTypeError(
            f"Cannot call a {jav_type_name(callee)} like a function.",
            filename=call_frame.code.filename,
            line=instr.line,
            column=instr.column,
            suggestion="Make sure you are calling a declared function.",
        )

    def _dispatch_exception(self, err: JavError, *, target_depth: int) -> bool:
        """Unwind call frames until an active `try` handler is found."""
        while len(self.frames) > target_depth:
            top = self.frames[-1]
            if top.handlers:
                handler = top.handlers.pop()
                self.stack.truncate(handler.stack_depth)
                self.stack.push(err.message)
                top.ip = handler.handler_ip
                return True
            if top.stop_on_return:
                return False
            self.frames.pop()
        return False

    def _exec_import(self, target: str, *, is_path: bool, alias: str | None, frame: CallFrame, ip: int) -> None:
        instr = frame.code.instructions[ip]

        if not is_path:
            stdlib_mod = self.bridge.get_stdlib(target)
            if stdlib_mod is not None:
                bind_name = alias or target
                frame.scope.define(bind_name, stdlib_mod)
                return

        file_path = self.bridge.resolve_module_path(
            target,
            current_filename=frame.code.filename,
            is_path=is_path,
            line=instr.line,
            column=instr.column,
        )
        cache_key = str(file_path.resolve())

        if cache_key in self._module_cache:
            module = self._module_cache[cache_key]
        else:
            if cache_key in self._loading_modules:
                raise JavImportError(
                    f"Circular import detected while loading '{target}'.",
                    filename=frame.code.filename,
                    line=instr.line,
                    column=instr.column,
                    suggestion="Move shared code into a third module so files don't import each other in a loop.",
                )
            mod_code = self.bridge.load_module_code(file_path, target, current_filename=frame.code.filename)
            verify_code_object(mod_code)

            module_scope = Scope()
            for b_name, b_fn in self.bridge.create_builtins().items():
                module_scope.define(b_name, b_fn)

            self._loading_modules.add(cache_key)
            saved_stack = self.stack
            self.stack = OperandStack()
            saved_depth = len(self.frames)
            self.frames.append(CallFrame(code=mod_code, scope=module_scope, stop_on_return=True))
            try:
                self._run_loop(target_depth=saved_depth)
            finally:
                self._loading_modules.discard(cache_key)
                del self.frames[saved_depth:]
                self.stack = saved_stack

            builtin_names = self.bridge.builtin_names
            exports = {
                k: v
                for k, v in module_scope.values.items()
                if k not in builtin_names and not k.startswith("\0")
            }
            module = JavModule(name=file_path.stem or target, exports=exports, path=cache_key)
            self._module_cache[cache_key] = module

        bind_name = alias or (file_path.stem if is_path else target)
        frame.scope.define(bind_name, module)
