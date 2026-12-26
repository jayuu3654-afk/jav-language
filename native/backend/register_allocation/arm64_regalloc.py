"""ARM64 AAPCS64 callee-saved register allocator (`x19`–`x28`) & verifier."""

from __future__ import annotations

from dataclasses import dataclass, field

from native.backend.register_allocation.live_intervals import LiveInterval, compute_live_intervals
from native.diagnostics import JavIRVerificationError
from native.ir.functions import IRFunction
from native.ir.types import IRType

ALLOCATABLE_ARM64_REGS: tuple[str, ...] = (
    "x19", "x20", "x21", "x22", "x23", "x24", "x25", "x26", "x27", "x28",
)

RESERVED_ARM64_REGS: frozenset[str] = frozenset(
    {
        "x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7",
        "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15",
        "x16", "x17", "x18", "x29", "x30", "sp", "xzr",
    }
)


@dataclass
class Arm64RegAllocResult:
    slot_to_reg: dict[int, str] = field(default_factory=dict)
    slot_to_spill: dict[int, int] = field(default_factory=dict)
    used_callee_regs: list[str] = field(default_factory=list)
    spill_count: int = 0
    intervals: list[LiveInterval] = field(default_factory=list)


def allocate_arm64_registers(fn: IRFunction, *, enabled: bool = True) -> Arm64RegAllocResult:
    """Linear-scan allocator assigning `i64`/`bool` intervals to AAPCS64 `x19`–`x28`."""
    intervals = compute_live_intervals(fn)
    res = Arm64RegAllocResult(intervals=intervals)
    if not enabled:
        for idx, s in enumerate(fn.slots):
            res.slot_to_spill[s.index] = idx
        res.spill_count = len(fn.slots)
        return res

    free_regs = list(ALLOCATABLE_ARM64_REGS)
    active: list[tuple[LiveInterval, str]] = []
    used: set[str] = set()
    next_spill = 0

    for iv in intervals:
        active.sort(key=lambda p: p[0].end)
        active = [(a_iv, a_r) for a_iv, a_r in active if a_iv.end >= iv.start or (free_regs.insert(0, a_r) and False)]
        if iv.ir_type not in (IRType.I64, IRType.BOOL):
            res.slot_to_spill[iv.slot] = next_spill
            next_spill += 1
            continue
        if free_regs:
            reg = free_regs.pop(0)
            res.slot_to_reg[iv.slot] = reg
            active.append((iv, reg))
            used.add(reg)
        else:
            res.slot_to_spill[iv.slot] = next_spill
            next_spill += 1

    for s in fn.slots:
        if s.index not in res.slot_to_reg and s.index not in res.slot_to_spill:
            res.slot_to_spill[s.index] = next_spill
            next_spill += 1

    res.used_callee_regs = [r for r in ALLOCATABLE_ARM64_REGS if r in used]
    res.spill_count = next_spill
    verify_arm64_regalloc(fn, res)
    return res


def verify_arm64_regalloc(fn: IRFunction, alloc: Arm64RegAllocResult) -> None:
    for slot_idx, reg in alloc.slot_to_reg.items():
        if reg in RESERVED_ARM64_REGS or reg not in ALLOCATABLE_ARM64_REGS:
            raise JavIRVerificationError(
                f"ARM64 allocator assigned invalid register '{reg}' to slot %{slot_idx} in '{fn.name}'.",
                filename=fn.filename,
            )
    by_reg: dict[str, list[LiveInterval]] = {}
    for iv in alloc.intervals:
        reg = alloc.slot_to_reg.get(iv.slot)
        if reg is not None:
            by_reg.setdefault(reg, []).append(iv)
    for reg, ivs in by_reg.items():
        ivs.sort(key=lambda x: (x.start, x.end))
        for i in range(len(ivs) - 1):
            if ivs[i].overlaps(ivs[i + 1]):
                raise JavIRVerificationError(
                    f"ARM64 register conflict in '{fn.name}': overlapping slots on {reg}.",
                    filename=fn.filename,
                )
