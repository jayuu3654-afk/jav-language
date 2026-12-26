# Native SSE2 Floating-Point Register Allocation

JAV v0.8.0 extends `native/backend/register_allocation/` with SSE2 register allocation for `f64` slots.

## Register Classes (`register_classes.py`)

- **GP callee-saved pool (5):** `%rbx`, `%r12`, `%r13`, `%r14`, `%r15` (allocated to `i64`/`bool` slots).
- **SSE2 caller-saved pool (8):** `%xmm8`–`%xmm15` (allocated **only** to `f64` intervals that do **not** cross any call instruction).
- **Reserved:** `%xmm0`–`%xmm7` (scratch and System V AMD64 floating-point argument/return registers), `%rsp`, `%rbp`, `%rax`, `%rcx`, `%rdx`, `%rsi`, `%rdi`, `%r8`–`%r11`.

## Modules

- `float_intervals.py`: computes conservative `[start, end]` intervals for `f64` slots (extended across backward loop jumps) and flags `crosses_call = True` if any call-clobbering op lies strictly inside `(start, end)`.
- `float_linear_scan.py`: assigns non-call-crossing intervals to `%xmm8`–`%xmm15`, spills call-crossing or overflow intervals to stack slots, and runs `verify_float_regalloc`.
- `x86_64_sysv.py`: emits `movsd`, `addsd`, `subsd`, `mulsd`, `divsd` directly against allocated `%xmm8`–`%xmm15` registers and handles mixed GP + XMM System V AMD64 calls cleanly inside `_emit_stdlib_call`.

## Verifier Rules (`verify_float_regalloc`)

- Rejects reserved registers (`%xmm0`–`%xmm7`).
- Rejects any XMM-allocated interval crossing a call.
- Rejects overlapping intervals assigned to the same `%xmm` register.
