"""JAV Bytecode Instruction Set (`JBC v1`) definitions.

Independent of Python's bytecode or object model so future native/systems VMs
can implement the exact same opcode table.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Any


class OpCode(IntEnum):
    """All opcodes supported by the JAV Virtual Machine (v1)."""

    # Stack & constants
    NOP = 0x00
    LOAD_CONST = 0x01
    POP_TOP = 0x02
    DUP_TOP = 0x03
    TO_BOOL = 0x04

    # Variables & scopes
    LOAD_NAME = 0x10
    STORE_NAME = 0x11
    DEFINE_TYPED = 0x12
    LOAD_FAST = 0x13     # JBC v2: indexed local slot load
    STORE_FAST = 0x14    # JBC v2: indexed local slot store

    # Arithmetic & unary
    BINARY_ADD = 0x20
    BINARY_SUB = 0x21
    BINARY_MUL = 0x22
    BINARY_DIV = 0x23
    BINARY_MOD = 0x24
    BINARY_POW = 0x25
    UNARY_NEG = 0x26
    UNARY_NOT = 0x27

    # Comparisons & containment
    COMPARE_EQ = 0x30
    COMPARE_NEQ = 0x31
    COMPARE_LT = 0x32
    COMPARE_LTE = 0x33
    COMPARE_GT = 0x34
    COMPARE_GTE = 0x35
    CONTAINS = 0x36
    IN_CONTAINER = 0x37
    NOT_IN_CONTAINER = 0x38

    # Control flow
    JUMP = 0x40
    POP_JUMP_IF_FALSE = 0x41
    POP_JUMP_IF_TRUE = 0x42

    # Collections & attributes
    BUILD_LIST = 0x50
    BUILD_DICT = 0x51
    GET_INDEX = 0x52
    SET_INDEX = 0x53
    GET_ATTR = 0x54
    SET_ATTR = 0x55

    # Functions & closures
    MAKE_FUNCTION = 0x60
    CALL_FUNCTION = 0x61
    CALL_IF_ZERO_ARG = 0x62
    RETURN_VALUE = 0x63
    MAKE_ASYNC_FUNCTION = 0x64  # JBC v2: async closure returning JavTask
    AWAIT_VALUE = 0x65          # JBC v2: suspend task until future/task resolves

    # Iteration
    MAKE_ITER = 0x70
    FOR_ITER = 0x71
    CHECK_REPEAT_COUNT = 0x72

    # Runtime, exceptions, modules & assertions
    SHOW = 0x80
    SETUP_TRY = 0x81
    POP_TRY = 0x82
    RAISE_ERROR = 0x83
    IMPORT_MODULE = 0x84
    EXPECT_ASSERT = 0x85
    HALT = 0xFF


JUMP_OPCODES: frozenset[OpCode] = frozenset(
    {
        OpCode.JUMP,
        OpCode.POP_JUMP_IF_FALSE,
        OpCode.POP_JUMP_IF_TRUE,
        OpCode.FOR_ITER,
        OpCode.SETUP_TRY,
    }
)

CONST_INDEX_OPCODES: frozenset[OpCode] = frozenset(
    {
        OpCode.LOAD_CONST,
        OpCode.MAKE_FUNCTION,
        OpCode.MAKE_ASYNC_FUNCTION,
    }
)

UNARY_EXPECT_MATCHERS: frozenset[str] = frozenset(
    {
        "to_be_true",
        "to_be_false",
        "to_be_none",
        "to_be_nothing",
    }
)

OPCODE_DOCS: dict[OpCode, str] = {
    OpCode.NOP: "Do nothing.",
    OpCode.LOAD_CONST: "Push constants[operand] onto the operand stack.",
    OpCode.POP_TOP: "Discard the top value from the operand stack.",
    OpCode.DUP_TOP: "Duplicate the top value on the operand stack.",
    OpCode.TO_BOOL: "Convert the top value to a JAV boolean.",
    OpCode.LOAD_NAME: "Resolve variable name in lexical scope and push its value.",
    OpCode.STORE_NAME: "Pop top value and store into variable name in current scope.",
    OpCode.DEFINE_TYPED: "Pop top value, validate against declared type, and bind variable.",
    OpCode.LOAD_FAST: "Push indexed local slot frame.locals[operand] (with scope fallback if unset).",
    OpCode.STORE_FAST: "Pop top value and store into indexed local slot frame.locals[operand].",
    OpCode.BINARY_ADD: "Pop b, a; push a + b (numbers, text concatenation, or list concat).",
    OpCode.BINARY_SUB: "Pop b, a; push a - b.",
    OpCode.BINARY_MUL: "Pop b, a; push a * b (numbers or text repetition).",
    OpCode.BINARY_DIV: "Pop b, a; push a / b.",
    OpCode.BINARY_MOD: "Pop b, a; push a % b.",
    OpCode.BINARY_POW: "Pop b, a; push a ** b.",
    OpCode.UNARY_NEG: "Pop a; push -a.",
    OpCode.UNARY_NOT: "Pop a; push not is_truthy(a).",
    OpCode.COMPARE_EQ: "Pop b, a; push a == b (bool != int).",
    OpCode.COMPARE_NEQ: "Pop b, a; push a != b.",
    OpCode.COMPARE_LT: "Pop b, a; push a < b.",
    OpCode.COMPARE_LTE: "Pop b, a; push a <= b.",
    OpCode.COMPARE_GT: "Pop b, a; push a > b.",
    OpCode.COMPARE_GTE: "Pop b, a; push a >= b.",
    OpCode.CONTAINS: "Pop item, container; push container contains item.",
    OpCode.IN_CONTAINER: "Pop container, item; push item in container.",
    OpCode.NOT_IN_CONTAINER: "Pop container, item; push item not in container.",
    OpCode.JUMP: "Unconditionally set instruction pointer to operand.",
    OpCode.POP_JUMP_IF_FALSE: "Pop condition; if falsy, jump to operand.",
    OpCode.POP_JUMP_IF_TRUE: "Pop condition; if truthy, jump to operand.",
    OpCode.BUILD_LIST: "Pop operand items and push a new list.",
    OpCode.BUILD_DICT: "Pop operand (key, value) pairs and push a new dict.",
    OpCode.GET_INDEX: "Pop index, container; push container[index].",
    OpCode.SET_INDEX: "Pop value, index, container; assign container[index] = value.",
    OpCode.GET_ATTR: "Pop target; push module export or dict field operand.",
    OpCode.SET_ATTR: "Pop value, target; assign dict field operand = value.",
    OpCode.MAKE_FUNCTION: "Build closure from CodeObject constants[operand] and push.",
    OpCode.CALL_FUNCTION: "Pop operand args and callee; invoke and push return value.",
    OpCode.CALL_IF_ZERO_ARG: "If top value is a 0-arg user closure, call it and push result.",
    OpCode.RETURN_VALUE: "Pop return value, check return type, unwind frame.",
    OpCode.MAKE_ASYNC_FUNCTION: "Build async closure from CodeObject constants[operand] returning a JavTask.",
    OpCode.AWAIT_VALUE: "Await a JavTask/JavFuture cooperatively (passes through non-future values).",
    OpCode.MAKE_ITER: "Pop iterable and push an iterator.",
    OpCode.FOR_ITER: "Peek iterator; push next item or pop and jump to operand.",
    OpCode.CHECK_REPEAT_COUNT: "Validate top value is a non-negative integer.",
    OpCode.SHOW: "Pop operand values, format, join with spaces, and print.",
    OpCode.SETUP_TRY: "Push exception handler pointing to operand.",
    OpCode.POP_TRY: "Pop the top exception handler from the current frame.",
    OpCode.RAISE_ERROR: "Pop message and raise a JavRuntimeError.",
    OpCode.IMPORT_MODULE: "Load module (target, is_path, alias) into current scope.",
    OpCode.EXPECT_ASSERT: "Assert matcher operand against stack values.",
    OpCode.HALT: "Stop VM execution cleanly.",
}


@dataclass(frozen=True)
class Instruction:
    """Single bytecode instruction with source location metadata."""

    opcode: OpCode
    operand: Any = None
    line: int = 1
    column: int = 1

    def __repr__(self) -> str:
        if self.operand is None:
            return f"{self.opcode.name} @{self.line}:{self.column}"
        return f"{self.opcode.name} {self.operand!r} @{self.line}:{self.column}"
