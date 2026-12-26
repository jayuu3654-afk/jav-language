"""SSE2 floating-point live interval analysis (call-crossing aware)."""

from __future__ import annotations

from dataclasses import dataclass

from native.ir.functions import IRFunction
from native.ir.instructions import IROp
from native.ir.types import IRType

# Ops that invoke a C runtime or user function (caller-saved XMM regs clobbered)
_CALL_CLOBBER_OPS: frozenset[IROp] = frozenset(
    {
        IROp.CALL,
        IROp.CALL_CLOSURE,
        IROp.STDLIB_CALL,
        IROp.SHOW_ITEM,
        IROp.SHOW_SEP,
        IROp.SHOW_NL,
        IROp.ASK,
        IROp.MOD_F64,
        IROp.POW_F64,
        IROp.ABS_F64,
        IROp.STR_CONCAT,
        IROp.STR_REPEAT,
        IROp.STR_GET,
        IROp.STR_UPPER,
        IROp.STR_LOWER,
        IROp.STR_TRIM,
        IROp.TO_TEXT,
        IROp.TYPE_OF,
        IROp.TO_BOOL,
        IROp.LIST_NEW,
        IROp.LIST_APPEND,
        IROp.LIST_POP,
        IROp.LIST_GET,
        IROp.LIST_SET,
        IROp.LIST_CONTAINS,
        IROp.DICT_NEW,
        IROp.DICT_SET,
        IROp.DICT_GET,
        IROp.DICT_CONTAINS,
        IROp.DICT_REMOVE,
        IROp.DICT_CLEAR,
        IROp.DICT_LEN,
        IROp.DICT_KEYS,
        IROp.DICT_VALUES,
        IROp.RETAIN,
        IROp.RELEASE,
        IROp.CHECK_REPEAT,
        IROp.GC_COLLECT,
        IROp.TRY_PUSH,
        IROp.TRY_POP,
        IROp.CHECK_EXC,
        IROp.EXC_TAKE,
        IROp.EXC_THROW,
        IROp.EXC_RETHROW,
        IROp.CLOSURE_NEW,
        IROp.CLOSURE_SET_ENV,
        IROp.CLOSURE_GET_ENV,
        IROp.CELL_NEW,
        IROp.CELL_SET,
        IROp.CELL_GET,
    }
)


@dataclass(frozen=True)
class FloatInterval:
    """Inclusive `[start, end]` live interval for an `IRType.F64` slot."""

    slot: int
    start: int
    end: int
    crosses_call: bool

    def overlaps(self, other: FloatInterval) -> bool:
        return not (self.end < other.start or other.end < self.start)


def compute_float_intervals(fn: IRFunction) -> list[FloatInterval]:
    """Compute conservative `[start, end]` intervals for all `f64` slots in `fn`."""
    flat: list[tuple[int, object]] = []
    block_start: dict[str, int] = {}
    call_positions: list[int] = []
    for blk in fn.blocks:
        block_start[blk.label] = len(flat)
        for ins in blk.instructions:
            pos = len(flat)
            flat.append((pos, ins))
            if ins.op in _CALL_CLOBBER_OPS:
                call_positions.append(pos)

    starts: dict[int, int] = {}
    ends: dict[int, int] = {}
    for p in fn.params:
        if p.ir_type == IRType.F64:
            starts[p.index] = 0
            ends[p.index] = 0

    for pos, ins in flat:
        dst = getattr(ins, "dst", None)
        args = getattr(ins, "args", ())
        if dst is not None and fn.slots[dst].ir_type == IRType.F64:
            starts.setdefault(dst, pos)
            ends[dst] = max(ends.get(dst, pos), pos)
        for a in args:
            if fn.slots[a].ir_type == IRType.F64:
                starts.setdefault(a, 0)
                ends[a] = max(ends.get(a, pos), pos)

    # Extend across backward loop jumps
    for pos, ins in flat:
        op = getattr(ins, "op", None)
        targets: list[str] = []
        if op == IROp.JUMP:
            targets.append(str(getattr(ins, "extra")))
        elif op == IROp.BRANCH:
            t, e = getattr(ins, "extra")
            targets.extend([str(t), str(e)])
        for lbl in targets:
            tgt_pos = block_start.get(lbl)
            if tgt_pos is not None and tgt_pos <= pos:
                for slot_idx in list(starts.keys()):
                    if starts[slot_idx] <= tgt_pos and ends[slot_idx] >= tgt_pos:
                        ends[slot_idx] = max(ends[slot_idx], pos)
                    elif tgt_pos <= starts[slot_idx] <= pos:
                        ends[slot_idx] = max(ends[slot_idx], pos)

    intervals: list[FloatInterval] = []
    for slot_idx, s in sorted(starts.items()):
        e = ends[slot_idx]
        crosses = any(s < cpos < e for cpos in call_positions)
        intervals.append(FloatInterval(slot=slot_idx, start=s, end=e, crosses_call=crosses))
    intervals.sort(key=lambda iv: (iv.start, iv.end, iv.slot))
    return intervals
