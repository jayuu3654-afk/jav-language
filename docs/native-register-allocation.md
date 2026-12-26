# Native Linear-Scan Register Allocation

JAV v0.7.0 adds a verified linear-scan register allocator (`native/backend/register_allocation/`) integrated with `X86_64SysVBackend`.

## Register Pool (`register_classes.py`)

- **Allocatable callee-saved GP registers (5):** `%rbx`, `%r12`, `%r13`, `%r14`, `%r15`.
- **Reserved:** `%rsp`, `%rbp`, `%rax`, `%rcx`, `%rdx`, `%rsi`, `%rdi`, `%r8`, `%r9`, `%r10`, `%r11`.

Using callee-saved registers guarantees that allocated scalar variables automatically survive every `call` instruction (both user functions and `libjav_rt.a` calls).

## Algorithm

1. `live_intervals.py`: flattens basic blocks and computes inclusive `[start, end]` intervals per slot, conservatively extending intervals across backward jumps (loops) so loop-carried variables are never clobbered.
2. `linear_scan.py`:
   - Allocates `i64` and `bool` slots to `%rbx`, `%r12`–`%r15`.
   - Keeps `f64` (SSE2) and managed ARC slots (`str`, `list`, `dict`) on stack spill slots for predictable zero-initialization and runtime calls.
   - Spills the longest-lived active interval when all 5 registers are occupied.
   - Runs `verify_regalloc` before assembly emission to reject reserved registers or overlapping intervals sharing a physical register.
3. `x86_64_sysv.py`:
   - Pushes only `used_callee_regs` in the prologue, maintains 16-byte stack alignment before every call, and restores registers in reverse order on every `RET`.

## CLI Toggle & Diagnostics

Pass `--no-regalloc` to disable register allocation (forces every slot to the stack):

```bash
python jav.py compile app.jav --target native -O2 --no-regalloc
```

Build metadata (`.javbuild.json`) records `regalloc_enabled` and `regalloc_stats` (`allocated_slots`, `spilled_slots`, `used_callee_regs`).

## Measured Impact

- On short 1k–10k iteration programs (~0.8–1.7 ms total), runtime is dominated by OS subprocess startup, so ON vs OFF differences fall inside noise.
- On a CPU-bound 20M-iteration arithmetic loop (`-O2`, median of 5 runs):
  - `regalloc` ON: **64.50 ms**
  - `regalloc` OFF: **100.06 ms** (~**1.55x faster**, ~35.5% runtime reduction)
