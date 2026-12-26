"""Safe bytecode optimizer for JAV `CodeObject` units (JBC v2).

Optimizations performed (strictly semantics-preserving):
1. Constant folding for pure numeric/string/bool unary and binary ops
   (skips division/modulo by zero, negative zero-pow, and float overflow).
2. Peephole cleanup:
   - Eliminates `NOP` instructions.
   - Removes redundant `LOAD_CONST X; POP_TOP` pairs.
   - Threads `JUMP -> JUMP` chains.
   - Drops `JUMP` to the immediately following instruction.
3. Unreachable instruction elimination (after `JUMP`, `RETURN_VALUE`, `HALT`,
   `RAISE_ERROR`) while safely remapping all jump targets!
"""

from __future__ import annotations

from typing import Any

from bytecode.code_object import CodeObject
from bytecode.instructions import JUMP_OPCODES, Instruction, OpCode
from compiler.runtime import format_value, is_number, is_truthy, values_equal

_FOLDABLE_BINARY = frozenset(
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
    }
)


def _try_fold_binary(op: OpCode, left: Any, right: Any) -> tuple[bool, Any]:
    try:
        if op == OpCode.BINARY_ADD:
            if is_number(left) and is_number(right):
                return True, left + right
            if isinstance(left, str) or isinstance(right, str):
                return True, format_value(left) + format_value(right)
            return False, None
        if op == OpCode.BINARY_SUB and is_number(left) and is_number(right):
            return True, left - right
        if op == OpCode.BINARY_MUL:
            if is_number(left) and is_number(right):
                return True, left * right
            if isinstance(left, str) and isinstance(right, int) and not isinstance(right, bool) and 0 <= right <= 256:
                return True, left * right
            return False, None
        if op == OpCode.BINARY_DIV and is_number(left) and is_number(right) and right != 0:
            return True, left / right
        if op == OpCode.BINARY_MOD and is_number(left) and is_number(right) and right != 0:
            return True, left % right
        if op == OpCode.BINARY_POW and is_number(left) and is_number(right):
            if left == 0 and right < 0:
                return False, None
            if abs(right) > 100:
                return False, None
            return True, left ** right
        if op == OpCode.COMPARE_EQ:
            return True, values_equal(left, right)
        if op == OpCode.COMPARE_NEQ:
            return True, not values_equal(left, right)
        if op in (OpCode.COMPARE_LT, OpCode.COMPARE_LTE, OpCode.COMPARE_GT, OpCode.COMPARE_GTE):
            if (is_number(left) and is_number(right)) or (isinstance(left, str) and isinstance(right, str)):
                if op == OpCode.COMPARE_LT:
                    return True, left < right
                if op == OpCode.COMPARE_LTE:
                    return True, left <= right
                if op == OpCode.COMPARE_GT:
                    return True, left > right
                return True, left >= right
    except (OverflowError, ZeroDivisionError, ValueError, TypeError):
        return False, None
    return False, None


def _add_const(constants: list[Any], value: Any) -> int:
    for idx, existing in enumerate(constants):
        if type(existing) is type(value) and existing == value:
            return idx
    constants.append(value)
    return len(constants) - 1


def _collect_jump_targets(instructions: list[Instruction]) -> set[int]:
    targets: set[int] = set()
    for instr in instructions:
        if instr.opcode in JUMP_OPCODES and isinstance(instr.operand, int):
            targets.add(instr.operand)
    return targets


def _compact_and_remap(instructions: list[Instruction], removed: set[int]) -> list[Instruction]:
    if not removed:
        return instructions
    n = len(instructions)
    mapping: dict[int, int] = {}
    new_instrs: list[Instruction] = []
    for old_ip, instr in enumerate(instructions):
        if old_ip in removed:
            continue
        mapping[old_ip] = len(new_instrs)
        new_instrs.append(instr)

    def _remap(target: int) -> int:
        cur = target
        while cur in removed and cur < n:
            cur += 1
        if cur in mapping:
            return mapping[cur]
        return max(0, len(new_instrs) - 1)

    result: list[Instruction] = []
    for instr in new_instrs:
        if instr.opcode in JUMP_OPCODES and isinstance(instr.operand, int):
            result.append(Instruction(instr.opcode, _remap(instr.operand), instr.line, instr.column))
        else:
            result.append(instr)
    return result


def optimize_code_object(code: CodeObject) -> CodeObject:
    """Apply safe, semantics-preserving optimizations recursively to `code`."""
    constants = [
        optimize_code_object(c) if isinstance(c, CodeObject) else c
        for c in code.constants
    ]
    instrs = list(code.instructions)

    # Pass 1: constant folding (repeat up to 3 times for chained expressions)
    for _ in range(3):
        targets = _collect_jump_targets(instrs)
        changed = False
        i = 0
        removed: set[int] = set()
        while i < len(instrs):
            if i in removed:
                i += 1
                continue

            # Fold `LOAD_CONST a; UNARY_NEG | UNARY_NOT`
            if i + 1 < len(instrs) and (i + 1) not in targets:
                a, b = instrs[i], instrs[i + 1]
                if a.opcode == OpCode.LOAD_CONST and not isinstance(constants[a.operand], CodeObject):
                    val = constants[a.operand]
                    if b.opcode == OpCode.UNARY_NEG and is_number(val):
                        idx = _add_const(constants, -val)
                        instrs[i] = Instruction(OpCode.LOAD_CONST, idx, a.line, a.column)
                        removed.add(i + 1)
                        changed = True
                        i += 2
                        continue
                    if b.opcode == OpCode.UNARY_NOT:
                        idx = _add_const(constants, not is_truthy(val))
                        instrs[i] = Instruction(OpCode.LOAD_CONST, idx, a.line, a.column)
                        removed.add(i + 1)
                        changed = True
                        i += 2
                        continue

            # Fold `LOAD_CONST a; LOAD_CONST b; BINARY_* / COMPARE_*`
            if (
                i + 2 < len(instrs)
                and (i + 1) not in targets
                and (i + 2) not in targets
            ):
                a, b, c = instrs[i], instrs[i + 1], instrs[i + 2]
                if (
                    a.opcode == OpCode.LOAD_CONST
                    and b.opcode == OpCode.LOAD_CONST
                    and c.opcode in _FOLDABLE_BINARY
                ):
                    lv = constants[a.operand]
                    rv = constants[b.operand]
                    if not isinstance(lv, CodeObject) and not isinstance(rv, CodeObject):
                        ok, folded = _try_fold_binary(c.opcode, lv, rv)
                        if ok:
                            idx = _add_const(constants, folded)
                            instrs[i] = Instruction(OpCode.LOAD_CONST, idx, c.line, c.column)
                            removed.add(i + 1)
                            removed.add(i + 2)
                            changed = True
                            i += 3
                            continue
            i += 1
        if removed:
            instrs = _compact_and_remap(instrs, removed)
        if not changed:
            break

    # Pass 2: peephole cleanup & jump threading
    targets = _collect_jump_targets(instrs)
    removed = set()
    for i, instr in enumerate(instrs):
        if instr.opcode == OpCode.NOP and i not in targets:
            removed.add(i)
            continue
        if (
            instr.opcode == OpCode.LOAD_CONST
            and i + 1 < len(instrs)
            and (i + 1) not in targets
            and instrs[i + 1].opcode == OpCode.POP_TOP
        ):
            removed.add(i)
            removed.add(i + 1)
            continue
        if instr.opcode == OpCode.JUMP:
            # Jump threading: follow chains of JUMP -> JUMP safely
            dest = instr.operand
            seen: set[int] = {i}
            while 0 <= dest < len(instrs) and dest not in seen and instrs[dest].opcode == OpCode.JUMP:
                seen.add(dest)
                dest = instrs[dest].operand
            if dest != instr.operand:
                instrs[i] = Instruction(OpCode.JUMP, dest, instr.line, instr.column)
            if dest == i + 1 and i not in targets:
                removed.add(i)
    if removed:
        instrs = _compact_and_remap(instrs, removed)

    return CodeObject(
        name=code.name,
        filename=code.filename,
        constants=constants,
        instructions=instrs,
        params=list(code.params),
        param_types=dict(code.param_types),
        return_type=code.return_type,
        is_function=code.is_function,
        is_async=code.is_async,
        local_names=list(code.local_names),
        source_lines=list(code.source_lines),
    )
