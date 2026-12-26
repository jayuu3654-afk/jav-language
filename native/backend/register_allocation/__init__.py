"""Linear-scan register allocation package for the JAV x86-64 backend."""

from native.backend.register_allocation.linear_scan import RegAllocResult, allocate_registers, verify_regalloc
from native.backend.register_allocation.live_intervals import LiveInterval, compute_live_intervals
from native.backend.register_allocation.register_classes import ALLOCATABLE_GP_REGS, RESERVED_REGS

__all__ = [
    "ALLOCATABLE_GP_REGS",
    "RESERVED_REGS",
    "LiveInterval",
    "compute_live_intervals",
    "RegAllocResult",
    "allocate_registers",
    "verify_regalloc",
]
