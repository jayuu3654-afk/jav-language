"""Linear-scan register allocator + verifier for JAV x86-64 backend."""

from __future__ import annotations

from dataclasses import dataclass, field

from native.backend.register_allocation.float_linear_scan import allocate_float_registers
from native.backend.register_allocation.live_intervals import LiveInterval, compute_live_intervals
from native.backend.register_allocation.register_classes import ALLOCATABLE_GP_REGS, RESERVED_REGS
from native.diagnostics import JavIRVerificationError
from native.ir.functions import IRFunction
from native.ir.types import IRType


@dataclass
class RegAllocResult:
    """Mapping from IR virtual slots to GP/XMM registers or stack spill slots."""

    slot_to_reg: dict[int, str] = field(default_factory=dict)
    slot_to_xmm: dict[int, str] = field(default_factory=dict)
    slot_to_spill: dict[int, int] = field(default_factory=dict)  # slot -> spill index (0, 1, ...)
    used_callee_regs: list[str] = field(default_factory=list)
    used_xmm_regs: list[str] = field(default_factory=list)
    spill_count: int = 0
    intervals: list[LiveInterval] = field(default_factory=list)


def allocate_registers(fn: IRFunction, *, enabled: bool = True) -> RegAllocResult:
    """Allocate callee-saved GP registers using linear scan; spill overflow to stack."""
    intervals = compute_live_intervals(fn)
    result = RegAllocResult(intervals=intervals)

    if not enabled:
        # Everything lives in stack spill slots (used for A/B benchmarks & -O0 debugging)
        for idx, slot in enumerate(fn.slots):
            result.slot_to_spill[slot.index] = idx
        result.spill_count = len(fn.slots)
        return result

    free_regs: list[str] = list(ALLOCATABLE_GP_REGS)
    active: list[tuple[LiveInterval, str]] = []
    used_set: set[str] = set()
    next_spill = 0

    for iv in intervals:
        # Expire intervals that ended strictly before current start
        active.sort(key=lambda pair: pair[0].end)
        still_active: list[tuple[LiveInterval, str]] = []
        for act_iv, act_reg in active:
            if act_iv.end < iv.start:
                free_regs.insert(0, act_reg)
            else:
                still_active.append((act_iv, act_reg))
        active = still_active

        # Only scalar i64/bool slots live in GP registers; floats/managed stay on stack
        eligible = iv.ir_type in (IRType.I64, IRType.BOOL)
        if not eligible:
            result.slot_to_spill[iv.slot] = next_spill
            next_spill += 1
            continue

        if free_regs:
            reg = free_regs.pop(0)
            result.slot_to_reg[iv.slot] = reg
            active.append((iv, reg))
            used_set.add(reg)
        else:
            # Spill the longest-lived active interval if it ends later than current
            active.sort(key=lambda pair: pair[0].end)
            longest_iv, longest_reg = active[-1]
            if longest_iv.end > iv.end:
                result.slot_to_reg.pop(longest_iv.slot, None)
                result.slot_to_spill[longest_iv.slot] = next_spill
                next_spill += 1
                active.pop()
                result.slot_to_reg[iv.slot] = longest_reg
                active.append((iv, longest_reg))
            else:
                result.slot_to_spill[iv.slot] = next_spill
                next_spill += 1

    # Allocate SSE2 registers for non-call-crossing `f64` intervals
    flt_alloc = allocate_float_registers(fn, enabled=enabled)
    result.slot_to_xmm = dict(flt_alloc.slot_to_xmm)
    result.used_xmm_regs = list(flt_alloc.used_xmm_regs)

    # Ensure every non-register slot in `fn` has a valid spill slot
    for slot in fn.slots:
        if (
            slot.index not in result.slot_to_reg
            and slot.index not in result.slot_to_xmm
            and slot.index not in result.slot_to_spill
        ):
            result.slot_to_spill[slot.index] = next_spill
            next_spill += 1

    result.used_callee_regs = [r for r in ALLOCATABLE_GP_REGS if r in used_set]
    result.spill_count = next_spill
    verify_regalloc(fn, result)
    return result


def verify_regalloc(fn: IRFunction, alloc: RegAllocResult) -> None:
    """Verify no reserved registers are used and no overlapping intervals share a register."""
    for slot_idx, reg in alloc.slot_to_reg.items():
        if reg in RESERVED_REGS or reg not in ALLOCATABLE_GP_REGS:
            raise JavIRVerificationError(
                f"Register allocator assigned invalid register '{reg}' to slot %{slot_idx} in '{fn.name}'.",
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
                    f"Register conflict in '{fn.name}': slots %{ivs[i].slot} and %{ivs[i + 1].slot} "
                    f"both assigned to {reg} with overlapping intervals.",
                    filename=fn.filename,
                )
