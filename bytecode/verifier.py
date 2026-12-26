"""Static bytecode verifier for JAV `CodeObject` units.

Must pass before the VM executes any deserialized or untrusted `.jbc` bytecode.
Checks:
- Valid opcodes.
- Valid operand types and value ranges.
- Valid constant-pool indices.
- Valid jump targets (within instruction stream bounds).
- Valid nested function metadata.
- Stack underflow / invalid `POP_TRY` sequences via abstract worklist simulation.
"""

from __future__ import annotations

from collections import deque

from bytecode.code_object import CodeObject
from bytecode.instructions import (
    CONST_INDEX_OPCODES,
    JUMP_OPCODES,
    UNARY_EXPECT_MATCHERS,
    OpCode,
)
from compiler.errors import JavError
from typechecker.types import TYPE_ALIASES


class BytecodeVerificationError(JavError):
    """Raised when bytecode fails static verification."""

    error_type = "VerificationError"


def _fail(message: str, code: CodeObject, ip: int | None = None) -> None:
    line = None
    col = None
    if ip is not None and 0 <= ip < len(code.instructions):
        line = code.instructions[ip].line
        col = code.instructions[ip].column
    raise BytecodeVerificationError(
        message,
        filename=code.filename,
        line=line,
        column=col,
        suggestion="Recompile the source file with 'jav compile' or inspect it with 'jav disassemble'.",
    )


def _check_operand(code: CodeObject, ip: int, op: OpCode, operand: object) -> None:
    if op in CONST_INDEX_OPCODES:
        if not isinstance(operand, int) or isinstance(operand, bool):
            _fail(f"Instruction {ip} ({op.name}): constant index must be an integer.", code, ip)
        if not (0 <= operand < len(code.constants)):
            _fail(
                f"Instruction {ip} ({op.name}): constant index {operand} out of range (0..{len(code.constants) - 1}).",
                code,
                ip,
            )
        if op in (OpCode.MAKE_FUNCTION, OpCode.MAKE_ASYNC_FUNCTION) and not isinstance(code.constants[operand], CodeObject):
            _fail(f"Instruction {ip} ({op.name}): constant[{operand}] is not a CodeObject.", code, ip)
        return

    if op in JUMP_OPCODES:
        if not isinstance(operand, int) or isinstance(operand, bool):
            _fail(f"Instruction {ip} ({op.name}): jump target must be an integer.", code, ip)
        if not (0 <= operand < len(code.instructions)):
            _fail(
                f"Instruction {ip} ({op.name}): jump target {operand} out of bounds (0..{len(code.instructions) - 1}).",
                code,
                ip,
            )
        return

    if op in (OpCode.LOAD_FAST, OpCode.STORE_FAST):
        if not isinstance(operand, int) or isinstance(operand, bool):
            _fail(f"Instruction {ip} ({op.name}): local slot index must be an integer.", code, ip)
        if not (0 <= operand < len(code.local_names)):
            _fail(
                f"Instruction {ip} ({op.name}): local slot {operand} out of range (0..{len(code.local_names) - 1}).",
                code,
                ip,
            )
        return

    if op in (OpCode.LOAD_NAME, OpCode.STORE_NAME, OpCode.GET_ATTR, OpCode.SET_ATTR):
        if not isinstance(operand, str) or not operand:
            _fail(f"Instruction {ip} ({op.name}): operand must be a non-empty string.", code, ip)
        return

    if op == OpCode.DEFINE_TYPED:
        if not (
            isinstance(operand, tuple)
            and len(operand) == 2
            and isinstance(operand[0], str)
            and operand[0]
            and isinstance(operand[1], str)
            and operand[1].lower() in TYPE_ALIASES
        ):
            _fail(f"Instruction {ip} (DEFINE_TYPED): invalid (name, type) operand {operand!r}.", code, ip)
        return

    if op in (OpCode.BUILD_LIST, OpCode.BUILD_DICT, OpCode.CALL_FUNCTION, OpCode.SHOW):
        if not isinstance(operand, int) or isinstance(operand, bool) or operand < 0:
            _fail(f"Instruction {ip} ({op.name}): count operand must be a non-negative integer.", code, ip)
        return

    if op == OpCode.IMPORT_MODULE:
        if not (
            isinstance(operand, tuple)
            and len(operand) == 3
            and isinstance(operand[0], str)
            and operand[0]
            and isinstance(operand[1], bool)
            and (operand[2] is None or isinstance(operand[2], str))
        ):
            _fail(f"Instruction {ip} (IMPORT_MODULE): malformed import operand {operand!r}.", code, ip)
        return

    if op == OpCode.EXPECT_ASSERT:
        if not isinstance(operand, str) or not operand:
            _fail(f"Instruction {ip} (EXPECT_ASSERT): matcher name must be a non-empty string.", code, ip)
        return

    # Zero-operand opcodes
    if operand is not None:
        _fail(f"Instruction {ip} ({op.name}): unexpected operand {operand!r}.", code, ip)


def _stack_effect(op: OpCode, operand: object) -> tuple[int, int]:
    """Return `(pops, pushes)` for an instruction (excluding special control-flow)."""
    if op in (OpCode.NOP, OpCode.HALT, OpCode.CHECK_REPEAT_COUNT, OpCode.SETUP_TRY, OpCode.POP_TRY, OpCode.IMPORT_MODULE):
        return (1, 1) if op == OpCode.CHECK_REPEAT_COUNT else (0, 0)
    if op in (OpCode.LOAD_CONST, OpCode.LOAD_NAME, OpCode.LOAD_FAST, OpCode.MAKE_FUNCTION, OpCode.MAKE_ASYNC_FUNCTION):
        return 0, 1
    if op in (OpCode.POP_TOP, OpCode.STORE_NAME, OpCode.STORE_FAST, OpCode.DEFINE_TYPED, OpCode.RAISE_ERROR, OpCode.RETURN_VALUE):
        return 1, 0
    if op == OpCode.DUP_TOP:
        return 1, 2
    if op in (OpCode.TO_BOOL, OpCode.UNARY_NEG, OpCode.UNARY_NOT, OpCode.GET_ATTR, OpCode.MAKE_ITER, OpCode.CALL_IF_ZERO_ARG, OpCode.AWAIT_VALUE):
        return 1, 1
    if op in (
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
        OpCode.GET_INDEX,
    ):
        return 2, 1
    if op == OpCode.SET_ATTR:
        return 2, 0
    if op == OpCode.SET_INDEX:
        return 3, 0
    if op == OpCode.BUILD_LIST:
        assert isinstance(operand, int)
        return operand, 1
    if op == OpCode.BUILD_DICT:
        assert isinstance(operand, int)
        return operand * 2, 1
    if op == OpCode.CALL_FUNCTION:
        assert isinstance(operand, int)
        return operand + 1, 1
    if op == OpCode.SHOW:
        assert isinstance(operand, int)
        return operand, 0
    if op == OpCode.EXPECT_ASSERT:
        return (1, 0) if operand in UNARY_EXPECT_MATCHERS else (2, 0)
    if op in (OpCode.POP_JUMP_IF_FALSE, OpCode.POP_JUMP_IF_TRUE):
        return 1, 0
    if op == OpCode.JUMP:
        return 0, 0
    return 0, 0


def verify_code_object(code: CodeObject) -> None:
    """Validate structure, operands, jumps, metadata, and stack safety of `code`."""
    if not isinstance(code, CodeObject):
        raise BytecodeVerificationError("Expected a CodeObject.")
    if not isinstance(code.name, str) or not code.name:
        _fail("CodeObject name must be a non-empty string.", code)
    if not isinstance(code.instructions, list) or len(code.instructions) == 0:
        _fail(f"CodeObject '{code.name}' has no instructions.", code)
    if not isinstance(code.params, list) or any(not isinstance(p, str) or not p for p in code.params):
        _fail(f"CodeObject '{code.name}' has malformed parameter list.", code)
    if not isinstance(code.param_types, dict):
        _fail(f"CodeObject '{code.name}' has malformed param_types.", code)
    for pname, ptype in code.param_types.items():
        if pname not in code.params or not isinstance(ptype, str) or ptype.lower() not in TYPE_ALIASES:
            _fail(f"CodeObject '{code.name}' has invalid parameter type ({pname!r}: {ptype!r}).", code)
    if code.return_type is not None:
        if not isinstance(code.return_type, str) or code.return_type.lower() not in TYPE_ALIASES:
            _fail(f"CodeObject '{code.name}' has invalid return type {code.return_type!r}.", code)

    # Validate constant pool & recursively verify nested function CodeObjects
    for idx, const in enumerate(code.constants):
        if isinstance(const, CodeObject):
            verify_code_object(const)
        elif not (const is None or isinstance(const, (bool, int, float, str))):
            _fail(f"Constant[{idx}] has unsupported type: {type(const).__name__}.", code)

    # Validate every instruction opcode and operand
    n = len(code.instructions)
    for ip, instr in enumerate(code.instructions):
        if not isinstance(instr.opcode, OpCode):
            _fail(f"Instruction {ip}: invalid opcode {instr.opcode!r}.", code, ip)
        _check_operand(code, ip, instr.opcode, instr.operand)

    # Abstract worklist verification of reachable stack depth and try-handler balance
    seen_depth: dict[int, int] = {0: 0}
    seen_try: dict[int, int] = {0: 0}
    queue: deque[tuple[int, int, int]] = deque([(0, 0, 0)])  # (ip, stack_depth, try_depth)

    while queue:
        ip, depth, try_depth = queue.popleft()
        if ip >= n:
            _fail(f"Execution falls off end of CodeObject '{code.name}'.", code, n - 1)
        instr = code.instructions[ip]
        op = instr.opcode
        operand = instr.operand

        if op == OpCode.POP_TRY and try_depth <= 0:
            _fail(f"Instruction {ip} (POP_TRY): no active exception handler to pop.", code, ip)

        if op == OpCode.FOR_ITER:
            # Must have at least 1 iterator on the stack
            if depth < 1:
                _fail(f"Instruction {ip} (FOR_ITER): stack underflow (no iterator).", code, ip)
            # Fallthrough pushes next item; exit pops iterator
            edges = [(ip + 1, depth + 1, try_depth), (operand, depth - 1, try_depth)]
        elif op == OpCode.SETUP_TRY:
            edges = [
                (ip + 1, depth, try_depth + 1),
                (operand, depth + 1, try_depth),  # Handler receives pushed error message
            ]
        elif op == OpCode.POP_TRY:
            edges = [(ip + 1, depth, try_depth - 1)]
        elif op == OpCode.JUMP:
            edges = [(operand, depth, try_depth)]
        elif op in (OpCode.POP_JUMP_IF_FALSE, OpCode.POP_JUMP_IF_TRUE):
            if depth < 1:
                _fail(f"Instruction {ip} ({op.name}): stack underflow.", code, ip)
            edges = [(ip + 1, depth - 1, try_depth), (operand, depth - 1, try_depth)]
        elif op in (OpCode.HALT, OpCode.RETURN_VALUE, OpCode.RAISE_ERROR):
            pops, _ = _stack_effect(op, operand)
            if depth < pops:
                _fail(f"Instruction {ip} ({op.name}): stack underflow (need {pops}, have {depth}).", code, ip)
            continue
        else:
            pops, pushes = _stack_effect(op, operand)
            if depth < pops:
                _fail(f"Instruction {ip} ({op.name}): stack underflow (need {pops}, have {depth}).", code, ip)
            edges = [(ip + 1, depth - pops + pushes, try_depth)]

        for next_ip, next_depth, next_try in edges:
            if not (0 <= next_ip < n):
                _fail(f"Instruction {ip} ({op.name}): control flow leaves bytecode bounds ({next_ip}).", code, ip)
            if next_ip not in seen_depth:
                seen_depth[next_ip] = next_depth
                seen_try[next_ip] = next_try
                queue.append((next_ip, next_depth, next_try))
            elif seen_depth[next_ip] != next_depth:
                _fail(
                    f"Instruction {next_ip}: inconsistent stack depth ({seen_depth[next_ip]} vs {next_depth}) reached from instruction {ip}.",
                    code,
                    next_ip,
                )
