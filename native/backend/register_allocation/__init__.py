"""Linear-scan GP + SSE2 register allocation package for the JAV x86-64 backend."""

from native.backend.register_allocation.float_intervals import FloatInterval, compute_float_intervals
from native.backend.register_allocation.float_linear_scan import (
    FloatRegAllocResult,
    allocate_float_registers,
    verify_float_regalloc,
)
from native.backend.register_allocation.linear_scan import RegAllocResult, allocate_registers, verify_regalloc
from native.backend.register_allocation.live_intervals import LiveInterval, compute_live_intervals
from native.backend.register_allocation.register_classes import (
    ALLOCATABLE_GP_REGS,
    ALLOCATABLE_XMM_REGS,
    RESERVED_REGS,
    RESERVED_XMM_REGS,
)

__all__ = [
    "ALLOCATABLE_GP_REGS",
    "ALLOCATABLE_XMM_REGS",
    "RESERVED_REGS",
    "RESERVED_XMM_REGS",
    "LiveInterval",
    "FloatInterval",
    "compute_live_intervals",
    "compute_float_intervals",
    "RegAllocResult",
    "FloatRegAllocResult",
    "allocate_registers",
    "allocate_float_registers",
    "verify_regalloc",
    "verify_float_regalloc",
]
