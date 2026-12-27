"""Conservative IR optimization pipeline (`-O0`, `-O1`, `-O2`).

Every pass preserves exact JAV semantics, evaluation order, and runtime
exceptions (never folds division/modulo by zero or overflow).
"""

from __future__ import annotations

import math
from collections import deque
from typing import Any

from native.ir.basic_blocks import BasicBlock
from native.ir.functions import IRFunction
from native.ir.instructions import IROp, IRInstr
from native.ir.module import IRModule
from native.ir.types import IRType

_PURE_CSE_OPS: frozenset[IROp] = frozenset(
    {
        IROp.ADD_I64,
        IROp.SUB_I64,
        IROp.MUL_I64,
        IROp.NEG_I64,
        IROp.ADD_F64,
        IROp.SUB_F64,
        IROp.MUL_F64,
        IROp.NEG_F64,
        IROp.NOT,
        IROp.CMP_I64,
        IROp.CMP_F64,
        IROp.CMP_BOOL,
    }
)


def _fold_binary_i64(op: IROp, a: int, b: int) -> tuple[bool, IRType, Any]:
    if op == IROp.ADD_I64:
        val = a + b
        if -(1 << 62) <= val <= (1 << 62):
            return True, IRType.I64, val
    elif op == IROp.SUB_I64:
        val = a - b
        if -(1 << 62) <= val <= (1 << 62):
            return True, IRType.I64, val
    elif op == IROp.MUL_I64:
        val = a * b
        if -(1 << 62) <= val <= (1 << 62):
            return True, IRType.I64, val
    elif op == IROp.MOD_I64 and b != 0:
        # Python/JAV floor-modulo semantics for negative numbers
        return True, IRType.I64, a % b
    elif op == IROp.DIV_I64 and b != 0:
        return True, IRType.F64, a / b
    elif op == IROp.POW_I64 and b >= 0 and b <= 62:
        val = a ** b
        if -(1 << 62) <= val <= (1 << 62):
            return True, IRType.I64, val
    return False, IRType.NONE, None


def _fold_binary_f64(op: IROp, a: float, b: float) -> tuple[bool, IRType, Any]:
    try:
        if op == IROp.ADD_F64:
            res = a + b
        elif op == IROp.SUB_F64:
            res = a - b
        elif op == IROp.MUL_F64:
            res = a * b
        elif op == IROp.DIV_F64 and b != 0.0:
            res = a / b
        else:
            return False, IRType.NONE, None
        if math.isfinite(res):
            return True, IRType.F64, res
    except (OverflowError, ZeroDivisionError):
        pass
    return False, IRType.NONE, None


def _fold_cmp(op: IROp, a: Any, b: Any, cmp_op: str) -> tuple[bool, bool]:
    if op == IROp.CMP_I64 or op == IROp.CMP_F64:
        if cmp_op == "==":
            return True, a == b
        if cmp_op == "!=":
            return True, a != b
        if cmp_op == "<":
            return True, a < b
        if cmp_op == "<=":
            return True, a <= b
        if cmp_op == ">":
            return True, a > b
        if cmp_op == ">=":
            return True, a >= b
    if op == IROp.CMP_BOOL:
        if cmp_op == "==":
            return True, bool(a) == bool(b)
        if cmp_op == "!=":
            return True, bool(a) != bool(b)
    return False, False


def _optimize_block_o1(blk: BasicBlock) -> None:
    """Local constant propagation, folding, copy propagation & branch folding."""
    consts: dict[int, tuple[IRType, Any]] = {}
    new_instrs: list[IRInstr] = []

    for ins in blk.instructions:
        # Handle terminators (fold constant conditional branches!)
        if ins.op == IROp.BRANCH:
            cond_slot = ins.args[0]
            if cond_slot in consts and consts[cond_slot][0] == IRType.BOOL:
                then_lbl, else_lbl = ins.extra
                target = then_lbl if consts[cond_slot][1] else else_lbl
                new_instrs.append(IRInstr(op=IROp.JUMP, extra=target, line=ins.line, column=ins.column))
            else:
                new_instrs.append(ins)
            continue

        if ins.op == IROp.CONST and ins.dst is not None:
            consts[ins.dst] = (ins.ir_type, ins.extra)
            new_instrs.append(ins)
            continue

        if ins.op == IROp.COPY and ins.dst is not None:
            src = ins.args[0]
            if src in consts:
                ctype, cval = consts[src]
                consts[ins.dst] = (ctype, cval)
                new_instrs.append(
                    IRInstr(op=IROp.CONST, dst=ins.dst, extra=cval, ir_type=ctype, line=ins.line, column=ins.column)
                )
            else:
                consts.pop(ins.dst, None)
                new_instrs.append(ins)
            continue

        # Fold unary numeric/bool ops
        if ins.dst is not None and len(ins.args) == 1 and ins.args[0] in consts:
            ctype, cval = consts[ins.args[0]]
            if ins.op == IROp.NEG_I64 and ctype == IRType.I64:
                val = -cval
                consts[ins.dst] = (IRType.I64, val)
                new_instrs.append(
                    IRInstr(op=IROp.CONST, dst=ins.dst, extra=val, ir_type=IRType.I64, line=ins.line, column=ins.column)
                )
                continue
            if ins.op == IROp.NEG_F64 and ctype == IRType.F64:
                val = -cval
                consts[ins.dst] = (IRType.F64, val)
                new_instrs.append(
                    IRInstr(op=IROp.CONST, dst=ins.dst, extra=val, ir_type=IRType.F64, line=ins.line, column=ins.column)
                )
                continue
            if ins.op == IROp.NOT and ctype == IRType.BOOL:
                val = not bool(cval)
                consts[ins.dst] = (IRType.BOOL, val)
                new_instrs.append(
                    IRInstr(op=IROp.CONST, dst=ins.dst, extra=val, ir_type=IRType.BOOL, line=ins.line, column=ins.column)
                )
                continue

        # Fold binary ops
        if ins.dst is not None and len(ins.args) == 2 and ins.args[0] in consts and ins.args[1] in consts:
            lt, lv = consts[ins.args[0]]
            rt, rv = consts[ins.args[1]]
            if ins.op in (IROp.ADD_I64, IROp.SUB_I64, IROp.MUL_I64, IROp.DIV_I64, IROp.MOD_I64, IROp.POW_I64):
                if lt == IRType.I64 and rt == IRType.I64:
                    ok, out_t, out_v = _fold_binary_i64(ins.op, lv, rv)
                    if ok:
                        consts[ins.dst] = (out_t, out_v)
                        new_instrs.append(
                            IRInstr(op=IROp.CONST, dst=ins.dst, extra=out_v, ir_type=out_t, line=ins.line, column=ins.column)
                        )
                        continue
            elif ins.op in (IROp.ADD_F64, IROp.SUB_F64, IROp.MUL_F64, IROp.DIV_F64):
                if lt == IRType.F64 and rt == IRType.F64:
                    ok, out_t, out_v = _fold_binary_f64(ins.op, lv, rv)
                    if ok:
                        consts[ins.dst] = (out_t, out_v)
                        new_instrs.append(
                            IRInstr(op=IROp.CONST, dst=ins.dst, extra=out_v, ir_type=out_t, line=ins.line, column=ins.column)
                        )
                        continue
            elif ins.op in (IROp.CMP_I64, IROp.CMP_F64, IROp.CMP_BOOL):
                ok, res = _fold_cmp(ins.op, lv, rv, str(ins.extra))
                if ok:
                    consts[ins.dst] = (IRType.BOOL, res)
                    new_instrs.append(
                        IRInstr(op=IROp.CONST, dst=ins.dst, extra=res, ir_type=IRType.BOOL, line=ins.line, column=ins.column)
                    )
                    continue

        # Invalidate overwritten slot
        if ins.dst is not None:
            consts.pop(ins.dst, None)
        new_instrs.append(ins)

    blk.instructions = new_instrs


def _optimize_block_cse(blk: BasicBlock) -> None:
    """Local Common Subexpression Elimination within a single basic block (-O2)."""
    available: dict[tuple[IROp, tuple[int, ...], Any], int] = {}
    new_instrs: list[IRInstr] = []

    for ins in blk.instructions:
        if ins.dst is not None:
            # Remove any cached expression depending on the overwritten slot
            to_drop = [k for k, v in available.items() if v == ins.dst or ins.dst in k[1]]
            for k in to_drop:
                available.pop(k, None)

        if ins.op in _PURE_CSE_OPS and ins.dst is not None:
            key = (ins.op, ins.args, ins.extra)
            if key in available:
                prev_slot = available[key]
                new_instrs.append(
                    IRInstr(
                        op=IROp.COPY,
                        dst=ins.dst,
                        args=(prev_slot,),
                        ir_type=ins.ir_type,
                        line=ins.line,
                        column=ins.column,
                    )
                )
                continue
            available[key] = ins.dst

        new_instrs.append(ins)

    blk.instructions = new_instrs


def _eliminate_unreachable_blocks(fn: IRFunction) -> None:
    """Drop basic blocks unreachable from the entry block."""
    if not fn.blocks:
        return
    bmap = fn.block_map()
    reachable: set[str] = set()
    queue: deque[str] = deque([fn.blocks[0].label])
    while queue:
        lbl = queue.popleft()
        if lbl in reachable or lbl not in bmap:
            continue
        reachable.add(lbl)
        for succ in bmap[lbl].successors():
            if succ not in reachable:
                queue.append(succ)
    fn.blocks = [b for b in fn.blocks if b.label in reachable]


# Never drop or reorder side-effecting / ARC / container ops during optimization.
_NEVER_REMOVE_OPS: frozenset[IROp] = frozenset(
    {
        IROp.RETAIN,
        IROp.RELEASE,
        IROp.GC_COLLECT,
        IROp.TRY_PUSH,
        IROp.TRY_POP,
        IROp.CHECK_EXC,
        IROp.EXC_TAKE,
        IROp.EXC_THROW,
        IROp.EXC_RETHROW,
        IROp.CELL_NEW,
        IROp.CELL_SET,
        IROp.CELL_GET,
        IROp.CLOSURE_NEW,
        IROp.CLOSURE_SET_ENV,
        IROp.CLOSURE_GET_ENV,
        IROp.CALL_CLOSURE,
        IROp.STDLIB_CALL,
        IROp.AWAIT_TASK,
        IROp.ASYNC_TASK_NEW,
        IROp.TASK_STATE_GET,
        IROp.TASK_FRAME_GET,
        IROp.TASK_YIELD_ON,
        IROp.TASK_TAKE_RESULT,
        IROp.TASK_COMPLETE,
        IROp.TASK_FAIL_EXC,
        IROp.THREAD_SPAWN,
        IROp.GLOBAL_GET,
        IROp.GLOBAL_SET,
        IROp.EXPECT_EQ,
        IROp.EXPECT_NEQ,
        IROp.EXPECT_BOOL,
        IROp.EXPECT_NONE,
        IROp.DICT_NEW,
        IROp.DICT_SET,
        IROp.DICT_GET,
        IROp.DICT_REMOVE,
        IROp.DICT_CLEAR,
        IROp.DICT_CONTAINS,
        IROp.DICT_LEN,
        IROp.DICT_KEYS,
        IROp.DICT_VALUES,
        IROp.LIST_NEW,
        IROp.LIST_APPEND,
        IROp.LIST_POP,
        IROp.LIST_SET,
        IROp.CALL,
        IROp.SHOW_ITEM,
        IROp.SHOW_SEP,
        IROp.SHOW_NL,
        IROp.ASK,
        IROp.CHECK_REPEAT,
        IROp.PANIC,
    }
)


def _remove_dead_pure_defs(fn: IRFunction) -> None:
    """Remove pure `CONST` / `COPY` instructions whose destination slot is never read."""
    used_slots: set[int] = set()
    for blk in fn.blocks:
        for ins in blk.instructions:
            used_slots.update(ins.args)
    for blk in fn.blocks:
        blk.instructions = [
            ins
            for ins in blk.instructions
            if not (
                ins.dst is not None
                and ins.op in (IROp.CONST, IROp.COPY)
                and ins.op not in _NEVER_REMOVE_OPS
                and ins.dst not in used_slots
                and not fn.slots[ins.dst].ir_type.is_refcounted
            )
        ]


def optimize_ir_module(module: IRModule, *, level: int = 1) -> IRModule:
    """Run conservative optimization passes matching `-O0`, `-O1`, or `-O2`."""
    if level <= 0:
        return module

    for fn in module.functions:
        for blk in fn.blocks:
            _optimize_block_o1(blk)
        _eliminate_unreachable_blocks(fn)
        if level >= 2:
            for blk in fn.blocks:
                _optimize_block_cse(blk)
            _remove_dead_pure_defs(fn)
            _eliminate_unreachable_blocks(fn)

    return module
