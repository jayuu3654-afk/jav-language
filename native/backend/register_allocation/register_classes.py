"""System V AMD64 register classes for linear-scan allocation."""

from __future__ import annotations

# Callee-saved GP registers: survive function calls when saved in prologue/epilogue.
# `%rax`, `%rcx`, `%rdx`, `%rsi`, `%rdi`, `%r8`–`%r11` remain reserved scratch/arg regs.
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
