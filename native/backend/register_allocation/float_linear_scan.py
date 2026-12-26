"""SSE2 linear-scan floating-point register allocator & verifier."""

from __future__ import annotations

from dataclasses import dataclass, field

from native.backend.register_allocation.float_intervals import FloatInterval, compute_float_intervals
from native.backend.register_allocation.register_classes import ALLOCATABLE_XMM_REGS, RESERVED_XMM_REGS
from native.diagnostics import JavIRVerificationError
from native.ir.functions import IRFunction


@dataclass
class FloatRegAllocResult:
    """Mapping from `f64` virtual slots to `%xmm8`–`%xmm15` (non-call-crossing only)."""

    slot_to_xmm: dict[int, str] = field(default_factory=dict)
    spilled_slots: list[int] = field(default_factory=list)
    used_xmm_regs: list[str] = field(default_factory=list)
    intervals: list[FloatInterval] = field(default_factory=list)


def allocate_float_registers(fn: IRFunction, *, enabled: bool = True) -> FloatRegAllocResult:
    """Assign non-call-crossing `f64` intervals to `%xmm8`–`%xmm15`; spill the rest."""
    intervals = compute_float_intervals(fn)
    result = FloatRegAllocResult(intervals=intervals)
    if not enabled:
        result.spilled_slots = [iv.slot for iv in intervals]
        return result

    free_regs = list(ALLOCATABLE_XMM_REGS)
    active: list[tuple[FloatInterval, str]] = []
    used: set[str] = set()

    for iv in intervals:
        active.sort(key=lambda p: p[0].end)
        still: list[tuple[FloatInterval, str]] = []
        for a_iv, a_reg in active:
            if a_iv.end < iv.start:
                free_regs.insert(0, a_reg)
            else:
                still.append((a_iv, a_reg))
        active = still

        if iv.crosses_call:
            result.spilled_slots.append(iv.slot)
            continue

        if free_regs:
            reg = free_regs.pop(0)
            result.slot_to_xmm[iv.slot] = reg
            active.append((iv, reg))
            used.add(reg)
        else:
            active.sort(key=lambda p: p[0].end)
            longest_iv, longest_reg = active[-1]
            if longest_iv.end > iv.end:
                result.slot_to_xmm.pop(longest_iv.slot, None)
                result.spilled_slots.append(longest_iv.slot)
                active.pop()
                result.slot_to_xmm[iv.slot] = longest_reg
                active.append((iv, longest_reg))
            else:
                result.spilled_slots.append(iv.slot)

    result.used_xmm_regs = [r for r in ALLOCATABLE_XMM_REGS if r in used]
    verify_float_regalloc(fn, result)
    return result


def verify_float_regalloc(fn: IRFunction, alloc: FloatRegAllocResult) -> None:
    """Verify no reserved XMM regs, no overlaps, and no call-crossing XMM assignments."""
    iv_by_slot = {iv.slot: iv for iv in alloc.intervals}
    by_reg: dict[str, list[FloatInterval]] = {}
    for slot_idx, reg in alloc.slot_to_xmm.items():
        if reg in RESERVED_XMM_REGS or reg not in ALLOCATABLE_XMM_REGS:
            raise JavIRVerificationError(
                f"Float register allocator assigned invalid register '{reg}' to slot %{slot_idx} in '{fn.name}'.",
                filename=fn.filename,
            )
        iv = iv_by_slot.get(slot_idx)
        if iv is not None:
            if iv.crosses_call:
                raise JavIRVerificationError(
                    f"Float register conflict in '{fn.name}': slot %{slot_idx} assigned to {reg} crosses a call.",
                    filename=fn.filename,
                )
            by_reg.setdefault(reg, []).append(iv)

    for reg, ivs in by_reg.items():
        ivs.sort(key=lambda x: (x.start, x.end))
        for i in range(len(ivs) - 1):
            if ivs[i].overlaps(ivs[i + 1]):
                raise JavIRVerificationError(
                    f"Float register conflict in '{fn.name}': slots %{ivs[i].slot} and %{ivs[i + 1].slot} "
                    f"both assigned to {reg} with overlapping intervals.",
                    filename=fn.filename,
                )
