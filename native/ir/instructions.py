"""Three-address instruction set for JAV IR."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from native.ir.types import IRType


class IROp(str, Enum):
    """Low-level, target-independent JAV IR opcodes."""

    # Data movement & constants
    CONST = "const"           # dst = const(ir_type, value)
    COPY = "copy"             # dst = src
    CAST_I64_TO_F64 = "i2f"   # dst(f64) = (double)src(i64)
    CAST_F64_TO_I64 = "f2i"   # dst(i64) = (int64_t)src(f64)
    TO_BOOL = "to_bool"       # dst(bool) = truthy(src, src_type)

    # Integer arithmetic
    ADD_I64 = "add.i64"
    SUB_I64 = "sub.i64"
    MUL_I64 = "mul.i64"
    DIV_I64 = "div.i64"       # yields f64 (matching JAV `/` semantics!)
    MOD_I64 = "mod.i64"
    POW_I64 = "pow.i64"
    NEG_I64 = "neg.i64"

    # Floating-point arithmetic
    ADD_F64 = "add.f64"
    SUB_F64 = "sub.f64"
    MUL_F64 = "mul.f64"
    DIV_F64 = "div.f64"
    MOD_F64 = "mod.f64"
    POW_F64 = "pow.f64"
    NEG_F64 = "neg.f64"

    # Boolean / string / runtime helpers
    NOT = "not"
    STR_CONCAT = "str.concat"     # dst(str) = concat(a, a_type, b, b_type)
    STR_REPEAT = "str.repeat"     # dst(str) = repeat(str, count)
    STR_LEN = "str.len"           # dst(i64) = len(str)
    STR_GET = "str.get"           # dst(str) = str[idx]
    STR_EQ = "str.eq"             # dst(bool) = (a == b)
    STR_CMP = "str.cmp"           # dst(i64) = strcmp(a, b)
    STR_CONTAINS = "str.contains" # dst(bool) = contains(haystack, needle)
    STR_UPPER = "str.upper"
    STR_LOWER = "str.lower"
    STR_TRIM = "str.trim"
    TO_TEXT = "to_text"           # dst(str) = format(src, src_type)
    TYPE_OF = "type_of"           # dst(str) = type_name(src_type)
    ABS_I64 = "abs.i64"
    ABS_F64 = "abs.f64"
    ASK = "ask"                   # dst(str) = read_line(prompt_str)

    # Comparisons (produce IRType.BOOL)
    CMP_I64 = "cmp.i64"           # operand = ("=="|"!="|"<"|"<="|">"|">=")
    CMP_F64 = "cmp.f64"
    CMP_BOOL = "cmp.bool"         # == or !=

    # Lists (native refcounted dynamic array)
    LIST_NEW = "list.new"         # dst(list) = new_list(cap)
    LIST_APPEND = "list.append"   # append(list, val, val_type)
    LIST_POP = "list.pop"         # dst(val_type) = pop(list, expected_tag)
    LIST_LEN = "list.len"         # dst(i64) = len(list)
    LIST_GET = "list.get"         # dst(val_type) = get(list, idx, expected_tag)
    LIST_SET = "list.set"         # set(list, idx, val, val_type)
    LIST_CONTAINS = "list.contains"

    # Dictionaries (native refcounted open-addressing hash table)
    DICT_NEW = "dict.new"         # dst(dict) = new_dict(cap)
    DICT_SET = "dict.set"         # set(dict, key, key_type, val, val_type)
    DICT_GET = "dict.get"         # dst(val_type) = get(dict, key, key_type, expected_tag)
    DICT_CONTAINS = "dict.contains"
    DICT_REMOVE = "dict.remove"   # dst(bool) = remove(dict, key, key_type)
    DICT_CLEAR = "dict.clear"
    DICT_LEN = "dict.len"         # dst(i64) = len(dict)
    DICT_KEYS = "dict.keys"       # dst(list) = keys(dict)
    DICT_VALUES = "dict.values"   # dst(list) = values(dict)

    # Reference counting & trial-deletion cycle GC
    RETAIN = "retain"
    RELEASE = "release"
    GC_COLLECT = "gc.collect"     # dst(i64) = collected cycle object count

    # Exception handling (explicit checked state; zero setjmp/longjmp)
    TRY_PUSH = "try.push"
    TRY_POP = "try.pop"
    CHECK_EXC = "exc.check"       # if jav_rt_exc_has() -> jump extra (catch/cleanup label)
    EXC_TAKE = "exc.take"         # dst(str) = message; clears active exception
    EXC_THROW = "exc.throw"       # set exception (msg_slot, extra=(exc_type, filename))
    EXC_RETHROW = "exc.rethrow"

    # Closures & mutable capture cells
    CELL_NEW = "cell.new"         # dst(cell) = new_cell(val, val_type)
    CELL_SET = "cell.set"         # cell_set(cell, val, val_type)
    CELL_GET = "cell.get"         # dst(val_type) = cell_get(cell)
    CLOSURE_NEW = "closure.new"   # dst(closure) = new_closure(fn_name, env_len)
    CLOSURE_SET_ENV = "closure.set_env"
    CLOSURE_GET_ENV = "closure.get_env"
    CALL_CLOSURE = "call.closure" # dst = call closure(closure_slot, user_args...)

    # Native standard library call (`math`, `files`, `json`, `random`, `time`, `text`, `http`)
    STDLIB_CALL = "stdlib.call"   # extra = NativeStdlibFn

    # Cooperative async/await (`JavTask`) & native test assertions (`expect`)
    AWAIT_TASK = "task.await"           # dst = await(task, expected_tag)
    ASYNC_TASK_NEW = "task.async_new"   # dst(task) = async_task_new(step_fn_name, frame)
    TASK_STATE_GET = "task.state_get"   # dst(i64) = get_step_state(task)
    TASK_FRAME_GET = "task.frame_get"   # dst(closure) = get_frame(task)
    TASK_YIELD_ON = "task.yield_on"     # yield_on(task, sub_task, next_state)
    TASK_TAKE_RESULT = "task.take_res"  # dst = take_wait_result(task, expected_tag, filename)
    TASK_COMPLETE = "task.complete"     # complete(task, val, val_type)
    TASK_FAIL_EXC = "task.fail_exc"     # fail_from_active_exc(task)
    EXPECT_EQ = "expect.eq"
    EXPECT_NEQ = "expect.neq"
    EXPECT_BOOL = "expect.bool"
    EXPECT_NONE = "expect.none"

    # Native OS thread spawn (`pthread_create`)
    THREAD_SPAWN = "thread.spawn"       # dst(thread) = spawn(extra=(fn_ir_name, ret_tag), args=(opt_arg,))

    # Cross-module shared mutable globals (.bss storage)
    GLOBAL_GET = "global.get"           # dst = load global(extra = sym_name)
    GLOBAL_SET = "global.set"           # store global(extra = sym_name, args=(val,))

    # Calls, output, errors
    CALL = "call"                 # dst = call fn_name(args...)
    SHOW_ITEM = "show.item"       # write value to stdout buffer without newline
    SHOW_SEP = "show.sep"         # write single space
    SHOW_NL = "show.nl"           # write newline and flush
    CHECK_REPEAT = "check.repeat" # panic if count < 0
    PANIC = "panic"               # fail(msg_str, filename, line)

    # Basic block terminators
    JUMP = "jmp"                  # -> target_block
    BRANCH = "br"                 # if cond -> then_block else else_block
    RET = "ret"                   # return [slot]


TERMINATOR_OPS: frozenset[IROp] = frozenset({IROp.JUMP, IROp.BRANCH, IROp.RET, IROp.PANIC})


@dataclass(frozen=True)
class IRInstr:
    """Single verified IR instruction carrying exact source metadata."""

    op: IROp
    dst: int | None = None          # destination virtual slot index
    args: tuple[int, ...] = ()      # source virtual slot indices
    arg_types: tuple[IRType, ...] = ()
    extra: Any = None               # constant value, cmp op, target label(s), fn name
    ir_type: IRType = IRType.VOID
    line: int = 1
    column: int = 1
