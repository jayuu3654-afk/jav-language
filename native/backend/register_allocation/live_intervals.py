"""Live interval computation over flattened IR instruction indices."""

from __future__ import annotations

from dataclasses import dataclass

from native.ir.functions import IRFunction
from native.ir.instructions import IROp
from native.ir.types import IRType


@dataclass(frozen=True)
class LiveInterval:
    """Inclusive `[start, end]` instruction-index range where a slot may be live."""

    slot: int
    start: int
    end: int
    ir_type: IRType

    def overlaps(self, other: LiveInterval) -> bool:
        return not (self.end < other.start or other.end < self.start)


def compute_live_intervals(fn: IRFunction) -> list[LiveInterval]:
    """Compute conservative linear live intervals across `fn`'s flattened blocks.

    Extends any slot defined before a backward loop jump and used inside the loop
    all the way to the end of the loop jump instruction so values live across
    loop iterations are NEVER clobbered by another variable.
    """
    flat: list[tuple[int, object]] = []
    block_start: dict[str, int] = {}
    for blk in fn.blocks:
        block_start[blk.label] = len(flat)
        for ins in blk.instructions:
            flat.append((len(flat), ins))

    starts: dict[int, int] = {}
    ends: dict[int, int] = {}

    # Incoming parameters are live from instruction 0
    for p in fn.params:
        starts[p.index] = 0
        ends[p.index] = 0

    for pos, ins in flat:
        dst = getattr(ins, "dst", None)
        args = getattr(ins, "args", ())
        if dst is not None:
            starts.setdefault(dst, pos)
            ends[dst] = max(ends.get(dst, pos), pos)
        for a in args:
            starts.setdefault(a, 0)
            ends[a] = max(ends.get(a, pos), pos)

    # Extend intervals across backward jumps (loops) for safety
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
                        # Slot reused inside loop body
                        ends[slot_idx] = max(ends[slot_idx], pos)

    intervals: list[LiveInterval] = []
    for slot_idx, s in sorted(starts.items()):
        intervals.append(
            LiveInterval(
                slot=slot_idx,
                start=s,
                end=ends[slot_idx],
                ir_type=fn.slots[slot_idx].ir_type,
            )
        )
    intervals.sort(key=lambda iv: (iv.start, iv.end, iv.slot))
    return intervals
