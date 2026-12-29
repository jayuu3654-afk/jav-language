# JAV v2.3.0 — Freestanding Trial-Deletion Cycle Collector (`native-core`)

## Overview

JAV v2.3.0 adds a freestanding **Bacon-Rajan / trial-deletion cycle collector** to the Linux x86-64 `native-core` runtime (`native/runtime_core/jav_core_x86_64.s`) — still built with **zero GCC, zero GNU `as`, zero GNU `ld`, zero `libc`, and zero external GC libraries**.

- **Linux ABI**: `9` (unchanged — reuses existing `JavGCHeader` fields `refcount`, `gc_refs`, `gc_kind`, `gc_state`, `gc_prev`, `gc_next` inside the 72-byte `JavList` layout)
- **Android ABI**: `5` (unchanged)
- **Threading model**: Single-threaded (atomic refcounting deferred; **not thread-safe**)
- **Compiler bootstrap host**: Python 3 (JAV is **not** self-hosting)

## Object Graph Architecture

Every live `JavList` is tracked in an intrusive doubly-linked list anchored at `jav_core_gc_head`:
- `jav_rt_list_new` inserts at the head in $O(1)$ using `gc_prev` (offset 32) and `gc_next` (offset 40).
- `jav_rt_list_release` (when `refcount == 0`) or GC reclamation unlinks in $O(1)$.
- Zero extra per-object heap allocations.

### Object States (`JavGCHeader.gc_state`, offset 24)
- `1` = `LIVE` (idle / unmarked)
- `2` = `DYING` (currently being destroyed; never re-enter release)
- `3` = `FRONTIER` (proven externally reachable during collection; children pending)
- `4` = `REACHABLE` (proven externally reachable; children expanded)
- `5` = `UNREACHABLE` (proven isolated cyclic garbage; queued for safe reclamation)

## Trial-Deletion Algorithm (`jav_core_gc_collect`)

1. **Phase 1 — Initialize trial counts**: Copy `gc_refs = refcount`, set `gc_state = 1`, count `examined`.
2. **Phase 2 — Subtract internal edges**: For every `JavList` `u` and every `JAV_TAG_LIST` (`tag == 5`) element `v`, decrement `v->gc_refs -= 1`.
3. **Phase 3 — Seed & iteratively propagate reachability** (O(1) stack space, no recursion):
   - Validate `gc_refs >= 0` (fatal invariant error if negative).
   - Count `candidates` (`gc_refs == 0`).
   - Seed `FRONTIER` (`gc_state = 3`) for every node with `gc_refs > 0` (holds an external root).
   - Fixed-point loop expands `FRONTIER` nodes to `REACHABLE` (`4`) and marks unmarked `JAV_TAG_LIST` children `FRONTIER` (`3`).
   - Remaining `1` nodes are mathematically unreachable from any external root → marked `UNREACHABLE` (`5`).
4. **Phase 4 — Safe reclamation**:
   - **Pass 4a**: Zero all slots of `UNREACHABLE` (`5`) nodes. If an unreachable node points to a `REACHABLE` (`4`) list, decrement that survivor's `refcount -= 1`. For non-list children (e.g., dynamic `JavStr`), call `jav_rt_release_val`. Set `length = 0`.
   - **Pass 4b**: Restore `REACHABLE` (`4`) nodes to `LIVE` (`1`). Unlink `UNREACHABLE` (`5`) nodes (`gc_state = 2`), accumulate mapped bytes, and free `items` + `JavList` via `jav_core_free`.

**Complexity**: Worst-case $O(V + E)$ for Phases 1, 2, and 4; Phase 3b is iterative fixed-point $O(D \cdot (V + E))$ in the worst case for graph diameter $D$, using **$O(1)$ call-stack space** (cannot stack-overflow on long cyclic chains).

## Root Tracking & Triggers

- **External roots**: Any reference not accounted for by internal `JavList` edges (local variables, caller temporaries, or explicit `jav_core_root_register` / `jav_core_root_unregister`).
- **Auto-trigger**: `jav_core_gc_collect()` runs automatically after `jav_core_gc_threshold` (default `64`) releases that leave `refcount > 0`, and once in `jav_rt_shutdown()` before process exit.
- **Public API**: `jav_core_gc_collect()`, `jav_core_gc_stats(out_ptr)`, `jav_core_gc_enable()`, `jav_core_gc_disable()`, `jav_core_gc_set_threshold(n)`, `jav_core_root_register(list)`, `jav_core_root_unregister(list)`.
- **Statistics** (64-byte struct written by `jav_core_gc_stats`): `collections`, `last_examined`, `last_candidates`, `last_reachable`, `last_cyclic`, `total_reclaimed`, `total_bytes_reclaimed`, `last_duration_ns` (via Linux `SYS_clock_gettime = 228`, `CLOCK_MONOTONIC = 1`).

## Cycle-Aware Display

`jav_rt_show_item` maintains a 64-entry active-path stack (`jav_core_show_stack`) and prints `[...]` when a cycle or depth 64 is encountered — matching Interpreter, VM, and compatibility native runtime output (`[[...]]`, `[1, 2, [...]]`, `[[[...]]]`).

## CLI

```bash
jav help gc
jav runtime gc
jav runtime gc stats
jav runtime gc collect
jav runtime verify
```

## Known Limitations & Deferred Items

- Bounded 64-slot `jav_core_freed_ring` (not universal UAF/double-free detection across OS `mmap` address reuse).
- Single-threaded only (atomic refcounting and OS threads deferred).
- Deferred from `native-core`: native dictionaries, floating-point runtime formatting, full `try`/`catch`, closures/cells, networking/OpenSSL, SQLite/PostgreSQL, Qt6, pthreads, ARM64 freestanding runtime, Windows/macOS formats, self-hosting.
