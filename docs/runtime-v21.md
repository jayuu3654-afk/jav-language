# JAV v2.1.0 — Freestanding Native Core Runtime (ABI v9)

## Overview

JAV v2.1.0 adds **`native/runtime_core/`** — a genuine freestanding Linux x86-64 core runtime assembled, archived, and statically linked **100% by JAV's own toolchain** (`jav-x86_64-assembler` + `jav-elf64-writer` + `jav-ar-writer` + `jav-elf64-linker`).

- **Zero GCC / CC**
- **Zero GNU `as` / GNU `ld`**
- **Zero `libc.so.6` / zero OS dynamic loader (`PT_INTERP`)**
- **Linux ABI**: `9` (unchanged; `JavStr` layout byte-for-byte identical)
- **Android ABI**: `5` (unchanged)

## Three Runtime Profiles

| Profile | Flag | Description | External Deps |
|---|---|---|---|
| `compatibility` (default) | `--runtime-profile compatibility` | Existing GCC-compiled C11 runtime (`libjav_rt.a`) with full lists, dicts, cycle GC, exceptions, closures, networking, SQLite, Qt6, pthreads | `gcc/cc`, `libc.so.6`, `libm.so.6`, `libpthread`, optional OpenSSL/SQLite/Qt6 |
| `native-core` | `--runtime-profile native-core` | Freestanding x86-64 syscall runtime (`libjav_core.a`, ~8 KB `ET_EXEC` binaries): `_start`, `exit`, `mmap`/`munmap`, `write`, `JavStr` ARC retain/release, `i64`/`bool`/`none`/`str` printing, functions, recursion | **None** (direct Linux x86-64 syscalls) |
| `extended` | `--runtime-profile extended` | Reserved compatibility profile for external system libraries (OpenSSL, SQLite, Qt6) | System libraries |

## Usage

```bash
python3 jav.py build hello.jav --target native --runtime-profile native-core -o hello_core
./hello_core
ldd ./hello_core   # -> not a dynamic executable
```

## Honest Scope Limitations (`native-core` v2.1.0)

Not yet ported into `native-core` (use `--runtime-profile compatibility` for these):
- Dictionaries, lists, Bacon-Rajan cycle GC, `try`/`catch` exceptions, closures/cells, float formatting
- Networking, OpenSSL/TLS, WebSocket, SQLite, IPC, pthreads, Qt6 GUI
- ARM64 freestanding runtime
- Python 3 remains the compiler bootstrap host.
