"""Stack-based Virtual Machine executing verified JAV bytecode (`JBC v1` / `v2`).

v0.5.0 upgrades:
- Indexed local variable slots (`LOAD_FAST` / `STORE_FAST`) for leaf functions.
- Integrated logical `JavHeap`, `JavAllocator`, `RootSet`, and `MarkSweepGC`.
- Cooperative async/await execution via `CooperativeScheduler` (`JavTask`,
  `JavFuture`, channels, mutexes, semaphores, cancellation, deadlock detection).
- Tight local dispatch loop inside `_run_loop` for lower Python overhead.

Completely independent of the tree-walking interpreter — does NOT generate
Python code and does NOT call Python `eval()`, `exec()`, or `pickle`.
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
from concurrency.futures import JavFuture
from concurrency.scheduler import CooperativeScheduler
from concurrency.tasks import JavTask, TaskState
from jav_gc import MarkSweepGC
from memory import JavAllocator, JavHeap, MemoryLimits, MemoryStats, ObjectKind, RootSet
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
from vm.frames import UNSET_LOCAL, CallFrame, ExceptionHandler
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


class _TaskSuspended(Exception):
    """Internal signal pausing the active async task on an unfinished future."""

    def __init__(self, future: JavFuture) -> None:
        super().__init__("suspended")
        self.future = future


class VirtualMachine:
    """Executes verified JAV `CodeObject` bytecode with managed heap & async scheduling."""

    def __init__(
        self,
        *,
        output_fn: Callable[[str], None] = print,
        input_fn: Callable[[str], str] = input,
        search_paths: list[Path] | None = None,
        sandbox_root: Path | None = None,
        memory_limits: MemoryLimits | None = None,
        track_heap: bool = True,
    ) -> None:
        self.bridge = RuntimeBridge(
            output_fn=output_fn,
            input_fn=input_fn,
            search_paths=search_paths,
            sandbox_root=sandbox_root,
        )
        self.track_heap = track_heap
        self.heap = JavHeap(memory_limits)
        self.roots = RootSet()
        self.gc = MarkSweepGC(self.heap, self.roots)
        self.allocator = JavAllocator(self.heap, gc_callback=self.gc.collect)
        self.scheduler = CooperativeScheduler()
        self._active_task: JavTask | None = None

        self.stack = OperandStack()
        self.frames: list[CallFrame] = []
        self.global_scope = Scope()
        for name, fn in self.bridge.create_builtins().items():
            self.global_scope.define(name, fn)
        self._module_cache: dict[str, JavModule] = {}
        self._loading_modules: set[str] = set()
        self.last_stack_trace: str | None = None

        # Register VM roots for mark-and-sweep GC
        self.roots.add_provider(self._collect_roots)

    def _collect_roots(self) -> list[Any]:
        objs: list[Any] = [self.global_scope]
        objs.extend(self.stack._items)
        objs.extend(self.frames)
        objs.extend(self._module_cache.values())
        objs.extend(self.scheduler.live_objects())
        return objs

    def collect_garbage(self) -> int:
        """Manually trigger a mark-and-sweep GC cycle on the logical JAV heap."""
        return self.gc.collect()

    def memory_stats(self) -> MemoryStats:
        """Return a snapshot of logical JAV heap usage and GC counters."""
        return self.heap.stats()

    def _track(self, kind: ObjectKind, payload: Any, *, pinned: bool = False) -> Any:
        if self.track_heap:
            self.allocator.alloc(kind, payload, pinned=pinned)
        return payload

    def run_source(self, source: str, *, filename: str = "<stdin>", optimize: bool = False) -> Any:
        """Compile JAV source to bytecode, verify it, and execute on the VM."""
        code = compile_source(source, filename=filename, optimize=optimize)
        return self.execute(code)

    def execute(self, code: CodeObject, *, scope: Scope | None = None, verify: bool = True) -> Any:
        """Verify and execute a compiled `CodeObject`, draining scheduled async tasks."""
        if verify:
            verify_code_object(code)

        entry_scope = scope if scope is not None else self.global_scope
        self.frames = [CallFrame(code=code, scope=entry_scope, stop_on_return=True)]
        self.stack.clear()
        self.last_stack_trace = None
        result = self._run_loop(target_depth=0)
        self._drain_scheduler()
        return result

    def _create_function_frame(
        self,
        callee: JavClosure,
        args: list[Any],
        *,
        call_filename: str = "<stdin>",
        line: int = 1,
        column: int = 1,
        stop_on_return: bool = False,
    ) -> CallFrame:
        code = callee.code
        expected = len(code.params)
        if len(args) != expected:
            raise JavRuntimeError(
                f"Function '{callee.name}' expects {expected} argument(s), got {len(args)}.",
                filename=call_filename,
                line=line,
                column=column,
                suggestion=f"Pass exactly {expected} argument(s) to '{callee.name}'.",
            )

        fn_scope = Scope(parent=callee.closure_scope)
        local_names = code.local_names
        if local_names:
            fast_locals: list[Any] = [UNSET_LOCAL] * len(local_names)
            for idx, (param_name, arg_val) in enumerate(zip(code.params, args)):
                fast_locals[idx] = arg_val
        else:
            fast_locals = []
            for param_name, arg_val in zip(code.params, args):
                expected_t = code.param_types.get(param_name)
                if expected_t is not None:
                    check_value_type(
                        arg_val,
                        expected_t,
                        context=f"parameter '{param_name}' of function '{callee.name}'",
                        filename=call_filename,
                        line=line,
                        column=column,
                    )
                fn_scope.define(param_name, arg_val, declared_type=expected_t)

        return CallFrame(code=code, scope=fn_scope, ip=0, stop_on_return=stop_on_return, locals=fast_locals)

    def _spawn_async_task(self, callee: JavClosure, args: list[Any], *, call_filename: str, line: int, column: int) -> JavTask:
        # Validate arg count & types eagerly on task creation
        entry_frame = self._create_function_frame(
            callee,
            args,
            call_filename=call_filename,
            line=line,
            column=column,
            stop_on_return=True,
        )

        def _init_task(task: JavTask) -> None:
            task.frames = [entry_frame]
            task.stack = []

        task = self.scheduler.spawn(callee.name, callee, args, start_fn=_init_task)
        self._track(ObjectKind.TASK, task)
        return task

    def _drain_scheduler(self) -> None:
        """Cooperatively run ready async tasks until queue & timers are empty."""
        while self.scheduler.has_work():
            self.scheduler.fire_due_timers()
            task = self.scheduler.pop_ready()
            if task is None:
                self.scheduler.wait_for_events()
                continue
            self._step_task(task)

    def _step_task(self, task: JavTask) -> None:
        if task.is_done:
            return
        if task.cancellation.is_cancelled:
            task.cancel(task.cancellation.reason)
            return

        saved_frames = self.frames
        saved_stack = self.stack
        saved_task = self._active_task

        task_stack = OperandStack()
        task_stack._items = task.stack
        self.frames = task.frames
        self.stack = task_stack
        self._active_task = task
        task.state = TaskState.RUNNING

        try:
            res = self._run_loop(target_depth=0)
            if not task.is_done:
                task.complete(res)
        except _TaskSuspended as susp:
            task.frames = self.frames
            task.stack = task_stack._items
            self.scheduler.suspend_task(task, susp.future)
        except JavError as err:
            task.fail(err)
        finally:
            self.frames = saved_frames
            self.stack = saved_stack
            self._active_task = saved_task

    def _run_loop(self, *, target_depth: int) -> Any:
        """Tight fetch-decode-execute loop with fast local slots & inline stack ops."""
        frames = self.frames
        stack_items = self.stack._items
        push = stack_items.append
        pop = stack_items.pop
        track_heap = self.track_heap
        binary_ops = _BINARY_OPCODES

        while len(frames) > target_depth:
            frame = frames[-1]
            instrs = frame.code.instructions
            consts = frame.code.constants
            locals_arr = frame.locals
            ip = frame.ip
            instr = instrs[ip]
            frame.ip = ip + 1
            op = instr.opcode
            operand = instr.operand

            try:
                if op == OpCode.LOAD_CONST:
                    push(consts[operand])
                    continue

                if op == OpCode.LOAD_FAST:
                    val = locals_arr[operand]
                    if val is UNSET_LOCAL:
                        val = frame.scope.load(
                            frame.code.local_names[operand],
                            filename=frame.code.filename,
                            line=instr.line,
                            column=instr.column,
                        )
                    push(val)
                    continue

                if op == OpCode.STORE_FAST:
                    locals_arr[operand] = pop()
                    continue

                if op == OpCode.LOAD_NAME:
                    push(
                        frame.scope.load(
                            operand,
                            filename=frame.code.filename,
                            line=instr.line,
                            column=instr.column,
                        )
                    )
                    continue

                if op == OpCode.STORE_NAME:
                    value = pop()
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

                if op in binary_ops:
                    right = pop()
                    left = pop()
                    # Fast inline paths for common numeric ops
                    if op == OpCode.BINARY_ADD and type(left) is int and type(right) is int:
                        push(left + right)
                    elif op == OpCode.BINARY_SUB and type(left) is int and type(right) is int:
                        push(left - right)
                    elif op == OpCode.BINARY_MUL and type(left) is int and type(right) is int:
                        push(left * right)
                    elif op == OpCode.COMPARE_LT and type(left) is int and type(right) is int:
                        push(left < right)
                    elif op == OpCode.COMPARE_LTE and type(left) is int and type(right) is int:
                        push(left <= right)
                    elif op == OpCode.COMPARE_GT and type(left) is int and type(right) is int:
                        push(left > right)
                    elif op == OpCode.COMPARE_EQ and type(left) is int and type(right) is int:
                        push(left == right)
                    else:
                        push(exec_binary_op(op, left, right))
                    continue

                if op == OpCode.POP_JUMP_IF_FALSE:
                    if not is_truthy(pop()):
                        frame.ip = operand
                    continue

                if op == OpCode.JUMP:
                    frame.ip = operand
                    continue

                if op == OpCode.POP_JUMP_IF_TRUE:
                    if is_truthy(pop()):
                        frame.ip = operand
                    continue

                if op == OpCode.POP_TOP:
                    pop()
                    continue

                if op == OpCode.DUP_TOP:
                    push(stack_items[-1])
                    continue

                if op == OpCode.TO_BOOL:
                    push(is_truthy(pop()))
                    continue

                if op == OpCode.NOP:
                    continue

                if op == OpCode.HALT:
                    frames.pop()
                    return None

                if op == OpCode.DEFINE_TYPED:
                    var_name, type_name = operand
                    value = pop()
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

                if op == OpCode.UNARY_NEG:
                    val = pop()
                    if not is_number(val):
                        raise JavTypeError(
                            f"Cannot negate a {jav_type_name(val)}.",
                            suggestion="Use '-' only before numbers or decimals.",
                        )
                    push(-val)
                    continue

                if op == OpCode.UNARY_NOT:
                    push(not is_truthy(pop()))
                    continue

                if op == OpCode.BUILD_LIST:
                    if operand == 0:
                        lst: list[Any] = []
                    else:
                        lst = stack_items[-operand:]
                        del stack_items[-operand:]
                    if track_heap:
                        self.allocator.alloc(ObjectKind.LIST, lst)
                    push(lst)
                    continue

                if op == OpCode.BUILD_DICT:
                    if operand == 0:
                        result: dict[Any, Any] = {}
                    else:
                        cnt = operand * 2
                        raw_pairs = stack_items[-cnt:]
                        del stack_items[-cnt:]
                        result = {}
                        for i in range(0, cnt, 2):
                            k = raw_pairs[i]
                            validate_dict_key(k)
                            result[k] = raw_pairs[i + 1]
                    if track_heap:
                        self.allocator.alloc(ObjectKind.DICT, result)
                    push(result)
                    continue

                if op == OpCode.GET_INDEX:
                    index = pop()
                    container = pop()
                    push(exec_get_index(container, index))
                    continue

                if op == OpCode.SET_INDEX:
                    index = pop()
                    container = pop()
                    value = pop()
                    exec_set_index(container, index, value)
                    continue

                if op == OpCode.GET_ATTR:
                    target = pop()
                    push(exec_get_attr(target, operand))
                    continue

                if op == OpCode.SET_ATTR:
                    target = pop()
                    value = pop()
                    exec_set_attr(target, operand, value)
                    continue

                if op == OpCode.MAKE_FUNCTION:
                    closure = JavClosure(code=consts[operand], closure_scope=frame.scope, is_async=False)
                    if track_heap:
                        self.allocator.alloc(ObjectKind.FUNCTION, closure)
                    push(closure)
                    continue

                if op == OpCode.MAKE_ASYNC_FUNCTION:
                    closure = JavClosure(code=consts[operand], closure_scope=frame.scope, is_async=True)
                    if track_heap:
                        self.allocator.alloc(ObjectKind.FUNCTION, closure)
                    push(closure)
                    continue

                if op == OpCode.AWAIT_VALUE:
                    awaited = pop()
                    if self._active_task is not None and self._active_task.cancellation.is_cancelled:
                        self._active_task.cancellation.check()
                    fut: JavFuture | None = None
                    if isinstance(awaited, JavTask):
                        fut = awaited.future
                    elif isinstance(awaited, JavFuture):
                        fut = awaited
                    if fut is None:
                        # Awaiting a plain value (e.g. synchronous `http.get`) resolves immediately
                        push(awaited)
                        continue
                    if fut.is_done:
                        push(fut.result())
                        continue
                    # If inside a scheduled task, suspend ONLY this task!
                    if self._active_task is not None:
                        # Step back to re-execute AWAIT_VALUE when resumed (value pushed back on stack)
                        push(awaited)
                        frame.ip = ip
                        raise _TaskSuspended(fut)
                    # Top-level `await` pumps scheduler cooperatively until `fut` resolves
                    while not fut.is_done:
                        self.scheduler.fire_due_timers()
                        next_task = self.scheduler.pop_ready()
                        if next_task is not None:
                            self._step_task(next_task)
                        else:
                            self.scheduler.wait_for_events()
                    push(fut.result())
                    continue

                if op == OpCode.CALL_FUNCTION:
                    if operand == 0:
                        args: list[Any] = []
                    else:
                        args = stack_items[-operand:]
                        del stack_items[-operand:]
                    callee = pop()
                    self._invoke_callable(callee, args, call_frame=frame, ip=ip)
                    continue

                if op == OpCode.CALL_IF_ZERO_ARG:
                    val = pop()
                    if isinstance(val, JavClosure) and len(val.code.params) == 0:
                        self._invoke_callable(val, [], call_frame=frame, ip=ip)
                    else:
                        push(val)
                    continue

                if op == OpCode.RETURN_VALUE:
                    ret_val = pop()
                    if frame.code.return_type is not None:
                        check_value_type(
                            ret_val,
                            frame.code.return_type,
                            context=f"return value of function '{frame.code.name}'",
                            filename=frame.code.filename,
                            line=instr.line,
                            column=instr.column,
                        )
                    frames.pop()
                    if frame.stop_on_return:
                        return ret_val
                    push(ret_val)
                    continue

                if op == OpCode.MAKE_ITER:
                    iterable = pop()
                    if isinstance(iterable, (list, str)):
                        items = list(iterable)
                    elif isinstance(iterable, dict):
                        items = list(iterable.keys())
                    else:
                        raise JavTypeError(
                            f"Cannot loop over {jav_type_name(iterable)}.",
                            suggestion="Use a list, dictionary, or text value in a 'for each' loop.",
                        )
                    push(JavIterator(items))
                    continue

                if op == OpCode.FOR_ITER:
                    it = stack_items[-1]
                    if it.has_next():
                        push(it.next_item())
                    else:
                        pop()
                        frame.ip = operand
                    continue

                if op == OpCode.CHECK_REPEAT_COUNT:
                    count = stack_items[-1]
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
                    if operand == 0:
                        values: list[Any] = []
                    else:
                        values = stack_items[-operand:]
                        del stack_items[-operand:]
                    self.bridge.output_fn(" ".join(format_value(v) for v in values))
                    continue

                if op == OpCode.SETUP_TRY:
                    frame.handlers.append(ExceptionHandler(handler_ip=operand, stack_depth=len(stack_items)))
                    continue

                if op == OpCode.POP_TRY:
                    if frame.handlers:
                        frame.handlers.pop()
                    continue

                if op == OpCode.RAISE_ERROR:
                    raise JavRuntimeError(format_value(pop()))

                if op == OpCode.IMPORT_MODULE:
                    target, is_path, alias = operand
                    self._exec_import(target, is_path=is_path, alias=alias, frame=frame, ip=ip)
                    continue

                if op == OpCode.EXPECT_ASSERT:
                    matcher = operand
                    if matcher in UNARY_EXPECT_MATCHERS:
                        exec_expect(matcher, pop())
                    else:
                        expected = pop()
                        actual = pop()
                        exec_expect(matcher, actual, expected)
                    continue

                raise JavRuntimeError(f"Unknown VM opcode: {op!r}")

            except _TaskSuspended:
                raise
            except JavError as err:
                attach_vm_context(err, frame, ip)
                trace_snapshot = list(frames)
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
            result = callee.callback(*args)
            if self.track_heap:
                if isinstance(result, list):
                    self.allocator.alloc(ObjectKind.LIST, result)
                elif isinstance(result, dict):
                    self.allocator.alloc(ObjectKind.DICT, result)
                elif type(result).__name__ == "JavChannel":
                    self.allocator.alloc(ObjectKind.CHANNEL, result)
                elif type(result).__name__ == "JavMutex":
                    self.allocator.alloc(ObjectKind.MUTEX, result)
                elif type(result).__name__ == "JavSemaphore":
                    self.allocator.alloc(ObjectKind.SEMAPHORE, result)
                elif type(result).__name__ == "JavFuture":
                    self.allocator.alloc(ObjectKind.FUTURE, result)
            self.stack._items.append(result)
            return

        if isinstance(callee, JavClosure):
            if callee.is_async:
                task = self._spawn_async_task(
                    callee,
                    args,
                    call_filename=call_frame.code.filename,
                    line=instr.line,
                    column=instr.column,
                )
                self.stack._items.append(task)
                return

            if len(self.frames) >= MAX_CALL_DEPTH:
                raise JavRuntimeError(
                    "Maximum function call depth reached (possible infinite recursion).",
                    suggestion="Check that your recursive function has a stopping condition.",
                )
            new_frame = self._create_function_frame(
                callee,
                args,
                call_filename=call_frame.code.filename,
                line=instr.line,
                column=instr.column,
                stop_on_return=False,
            )
            self.frames.append(new_frame)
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
                self.stack._items.append(err.message)
                top.ip = handler.handler_ip
                return True
            if top.stop_on_return:
                return False
            self.frames.pop()
        return False

    def _exec_import(self, target: str, *, is_path: bool, alias: str | None, frame: CallFrame, ip: int) -> None:
        instr = frame.code.instructions[ip]

        if not is_path:
            stdlib_mod = self.bridge.get_stdlib(target, scheduler=self.scheduler)
            if stdlib_mod is not None:
                self._track(ObjectKind.MODULE, stdlib_mod, pinned=True)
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
            module = JavModule(name=file_path.stem or target, exports=exports, path=cache_key, env=module_scope)
            self._track(ObjectKind.MODULE, module, pinned=True)
            self._module_cache[cache_key] = module

        bind_name = alias or (file_path.stem if is_path else target)
        frame.scope.define(bind_name, module)
