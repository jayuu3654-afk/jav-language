# JAV v2.2.0 — Freestanding Managed Memory & Native Lists (`native-core`)

## Overview

JAV v2.2.0 extends the freestanding Linux x86-64 `native-core` runtime (`native/runtime_core/jav_core_x86_64.s`) with a managed `mmap`/`munmap` allocator and ABI v9-compatible `JavList` support — still built with **zero GCC, zero GNU `as`, zero GNU `ld`, and zero `libc`**.

- **Linux ABI**: `9` (unchanged; `JavStr`, `JavBox`, `JavList` layouts match `jav_rt.h` byte-for-byte)
- **Android ABI**: `5` (unchanged)
- **Threading model**: Single-threaded (atomic refcounting deferred)

## Managed Memory Architecture

- `jav_core_alloc(size)` / `jav_core_free(ptr)` backed by Linux `SYS_mmap` (9) and `SYS_munmap` (11).
- 16-byte header immediately before every returned pointer: `{ magic = "JAVMEM22", mapped_size }`.
- Overflow check rejects requests > 256 MiB.
- Invalid or double-free clears the magic word and exits with code `1` + stderr diagnostic.
- Live allocation tracking globals in `.bss`: `jav_core_alloc_count`, `jav_core_free_count`, `jav_core_live_objects`, `jav_core_live_bytes`, `jav_core_peak_bytes`.

## Native List Operations (ABI v9 `JavList`)

- `jav_rt_list_new(cap)` (dynamic minimum cap = 4)
- `jav_rt_list_retain(list)` / `jav_rt_list_release(list)` (marks `gc_state = 2` dying before releasing elements to prevent re-entrant double-free)
- `jav_rt_list_append(list, bits, tag)` (2x dynamic growth, retains managed items, **direct self-cycle guard**)
- `jav_rt_list_get(list, idx, ...)` / `jav_rt_list_set(list, idx, bits, tag, ...)` (positive + negative index support, strict bounds check, cycle guard on set)
- `jav_rt_list_pop(list, ...)` (empty-list guard)
- `jav_rt_list_len(list)` / `jav_rt_list_clear(list)`
- `jav_rt_show_item` prints lists recursively (`[10, 99, 30]`, `[alpha, beta]`, `[]`).

## Acyclic Policy (Cycle GC Deferred)

In `native-core` v2.2.0, the Bacon-Rajan cycle collector is **not** ported yet. Direct self-cycles (`append with xs, xs` or `set xs[0] to xs`) are rejected immediately with `Error: cyclic list reference not supported in native-core` and exit code `1`. Indirect multi-object cycles remain deferred until the cycle GC is ported.

## CLI

```bash
python3 jav.py runtime info
python3 jav.py runtime check
python3 jav.py runtime doctor
python3 jav.py runtime memory
python3 jav.py runtime verify
python3 jav.py build app.jav --target native --runtime-profile native-core -o app_core
```

## Deferred from `native-core`

- Native dictionaries, Bacon-Rajan cycle GC, floating-point runtime formatting, full `try`/`catch` exceptions, closures/cells, networking/OpenSSL, SQLite, Qt6, pthreads, ARM64 freestanding runtime, Windows/macOS formats, self-hosting.
