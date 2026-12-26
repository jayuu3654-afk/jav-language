"""System V AMD64 register classes for GP and SSE2 linear-scan allocation."""

from __future__ import annotations

# Callee-saved GP registers: survive function calls when saved in prologue/epilogue.
ALLOCATABLE_GP_REGS: tuple[str, ...] = ("%rbx", "%r12", "%r13", "%r14", "%r15")

RESERVED_REGS: frozenset[str] = frozenset(
    {
        "%rsp",
        "%rbp",
        "%rax",
        "%rcx",
        "%rdx",
        "%rsi",
        "%rdi",
        "%r8",
        "%r9",
        "%r10",
        "%r11",
    }
)

# SSE2 registers reserved for scratch/arguments: `%xmm0`–`%xmm7`.
# `%xmm8`–`%xmm15` are allocated ONLY to `f64` intervals that do NOT cross any call
# (all XMM registers are caller-saved under System V AMD64).
ALLOCATABLE_XMM_REGS: tuple[str, ...] = (
    "%xmm8",
    "%xmm9",
    "%xmm10",
    "%xmm11",
    "%xmm12",
    "%xmm13",
    "%xmm14",
    "%xmm15",
)

RESERVED_XMM_REGS: frozenset[str] = frozenset(
    {f"%xmm{i}" for i in range(8)}
)
