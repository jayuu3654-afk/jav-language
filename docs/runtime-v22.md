# JAV v2.2.1 — Freestanding Managed Memory & Native Lists (`native-core`)

## Overview

JAV v2.2.1 stabilizes the freestanding Linux x86-64 `native-core` runtime (`native/runtime_core/jav_core_x86_64.s`) — still built with **zero GCC, zero GNU `as`, zero GNU `ld`, and zero `libc`**.

- **Linux ABI**: `9` (unchanged; `JavStr`, `JavBox`, `JavList` layouts match `jav_rt.h` byte-for-byte)
- **Android ABI**: `5` (unchanged)
- **Threading model**: Single-threaded (atomic refcounting deferred; **not thread-safe**)
- **Compiler bootstrap host**: Python 3 (JAV is **not** self-hosting)

## Managed Memory Architecture

- `jav_core_alloc(size)` / `jav_core_free(ptr)` backed by Linux `SYS_mmap` (9) and `SYS_munmap` (11).
- 16-byte header immediately before every returned pointer: `{ magic = "JAVMEM22", mapped_size }`.
- Alignment: `mmap` returns 4096-byte page-aligned addresses; returned user pointers (`raw + 16`) are 16-byte aligned.
- Overflow & failure guards:
  - `jav_core_alloc` rejects `size <= 0` or `size > 256 MiB` (`268,435,456` bytes).
  - `SYS_mmap` failure is checked with `cmpq $-4095, %rax; jae .Lalloc_oom`.
  - `SYS_munmap` failure is checked (`testq %rax, %rax; jne .Lfree_bad`).
  - `jav_core_free` validates low/null-page (`< 4096`), 16-byte alignment, bounded 64-slot freed ring, `JAVMEM22` magic, and page-rounded `mapped_size` before clearing magic and unmapping.
- Live allocation tracking globals in `.bss`: `jav_core_alloc_count`, `jav_core_free_count`, `jav_core_live_objects`, `jav_core_live_bytes`, `jav_core_peak_bytes`.

### Freed-Address Ring Buffer Limitations (Not Universal Detection)

`jav_core_freed_ring` is a **bounded 64-slot** FIFO ring buffer:
- After 64 subsequent frees, an older freed address is evicted from the ring.
- When the OS kernel reuses a previously freed `mmap` address, `jav_core_alloc` clears that address from the ring — meaning a **stale pointer** holding the old address becomes indistinguishable from the new live allocation.
- Therefore, `native-core` does **not** guarantee universal double-free or use-after-free detection.

## Native List Operations (ABI v9 `JavList`)

- Shared handle validator `.Lchk_list_handle` checks `ptr >= 4096`, 16-byte alignment, bounded 64-slot freed ring, `gc_kind == 5`, `gc_state == 1`, and `refcount > 0`.
- `jav_rt_list_new(cap)`: minimum capacity 4, maximum capacity `16,777,216` (`16,777,216 * 16 = 256 MiB` overflow guard).
- `jav_rt_list_retain(list)`: overflow guard rejects `refcount == 0x7fffffffffffffff`.
- `jav_rt_list_release(list)`: marks `gc_state = 2` (dying) before releasing elements to prevent re-entrant double-free; `NULL` is a no-op.
- `jav_rt_list_append(list, bits, tag)`: 2x dynamic growth with `16,777,216` overflow guard, retains managed items, direct + bounded indirect cycle guard.
- `jav_rt_list_get(list, idx, ...)` / `jav_rt_list_set(list, idx, bits, tag, ...)`: positive + negative indexing, strict bounds check, cycle guard on `set`.
- `jav_rt_list_pop(list)`: empty-list guard, transfers element ownership to caller, clears popped slot to `0`.
- `jav_rt_list_len(list)` / `jav_rt_list_clear(list)` (clears released slots to `0`).
- `jav_rt_show_item`: prints lists recursively with a recursion depth limit of `64` (`jav_core_show_depth`).

## Acyclic Policy (Cycle GC Deferred)

In `native-core` v2.2.1, the Bacon-Rajan cycle collector is **not** ported yet:
- **Direct self-cycles** (`append with xs, xs` or `set xs[0] to xs`) are rejected immediately with `Error: cyclic list reference not supported in native-core` and exit code `1`.
- **Indirect cycles** (`A -> B -> A`, `A -> B -> C -> A`, etc.) are rejected via a bounded DFS check (`.Llist_contains`, max depth `64`) on `append` and `set` when `tag == 5`.
- **Nesting beyond depth 64** fails closed with the same cyclic-reference error so cycles cannot bypass detection via deep nesting.
- **Non-cyclic DAGs** (a shared child list referenced by multiple parent lists within depth 64) remain supported.

## CLI

```bash
jav help runtime
jav help memory
jav help build
jav runtime info
jav runtime check
jav runtime doctor
jav runtime memory
jav runtime verify
jav build app.jav --target native --runtime-profile native-core -o app_core
```

## Deferred from `native-core`

- Native dictionaries, Bacon-Rajan cycle GC, floating-point runtime formatting, full `try`/`catch` exceptions, closures/cells, networking/OpenSSL, SQLite/PostgreSQL, Qt6, pthreads/atomic refcounting, ARM64 freestanding runtime, Windows/macOS formats, self-hosting.
