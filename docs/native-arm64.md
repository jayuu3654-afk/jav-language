# ARM64 Linux Backend (`aarch64-linux-aapcs64` — Partial)

Status: **PARTIAL (assembly generation & register allocator implemented; cross-assembling/execution not available on this host).**

## What Is Implemented

- `native/backend/arm64_aapcs64.py`: emits valid GNU AArch64 assembly (`.arch armv8-a`, `stp`/`ldp x29, x30`, `x0`–`x7` calling convention, 16-byte stack alignment, `.rodata` immortal strings, DWARF `.file`/`.loc`, integer/float ops, branches, calls, ARC retain/release, `show`, string concat).
- `native/backend/register_allocation/arm64_regalloc.py`: linear-scan allocator targeting AAPCS64 callee-saved registers `x19`–`x28` with verifier rejecting reserved registers and overlapping intervals.
- CLI: `jav build app.jav --arch arm64 --emit-asm -o app.s` writes genuine AAPCS64 assembly cleanly.

## Toolchain Status on This Host

`aarch64-linux-gnu-as`, `aarch64-linux-gnu-gcc`, and `qemu-aarch64` are **not installed**. Running `jav build app.jav --arch arm64` without `--emit-asm` fails explicitly with `JavLinkError` recommending `--emit-asm` or installing `gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu`.

## Not Yet Lowered on ARM64

Dictionary ops, closures, exceptions, async tasks, and stdlib calls emit explicit `// TODO(arm64-partial)` markers and are not yet complete on ARM64. Full native execution remains on **`x86_64-linux-sysv`**.
