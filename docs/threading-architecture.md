# JAV v1.2.0 Threading Architecture (`ABI v7`)

## 1. Pre-v1.2 Audit Summary (Mutable Global State)

Every mutable static global identified during the v1.2.0 audit of `native/runtime/src/*.c`:

| File | Global(s) | Pre-v1.2 Risk | v1.2.0 Resolution |
|---|---|---|---|
| `jav_rt.c` | `g_try_depth`, `g_has_exc`, `g_exc_type`, `g_exc_msg`, `g_exc_file`, `g_exc_line` | Cross-thread exception corruption | Moved to **`_Thread_local JavThreadContext`** (isolated per OS thread) |
| `jav_rt.c` | `g_live_*`, `g_total_allocs`, `g_total_frees`, `g_peak_allocs` | Data races on allocation counters | Converted to **atomic operations** (`__atomic_add_fetch` / `__atomic_sub_fetch` / CAS peak) |
| `jav_rt.c` | `JavStr.refcount`, `JavGCHeader.refcount` | Race between concurrent retain and final release | Converted to **atomic refcounts** (`__ATOMIC_RELAXED` retain, `__ATOMIC_ACQ_REL` release) |
| `jav_rt.c` | `g_gc_head`, `g_gc_tail`, `g_gc_candidates`, `g_gc_cycles`, `g_gc_collected`, `g_gc_in_progress` | Doubly-linked list corruption & mid-use collection | Protected by **`pthread_mutex_t g_gc_lock`** + **active-worker deferral** (`jav_rt_gc_collect()` defers while `g_active_workers > 0`, runs safely on main thread after `join` / at shutdown) |
| `jav_async.c` | `g_tasks`, `g_task_len`, `g_task_cap`, `g_sched_cursor` | Shared cooperative scheduler race | Moved to **`_Thread_local`** (each OS thread has its own isolated async scheduler!) |
| `jav_stdlib.c` | `g_rng_state[4]`, `g_rng_seeded` | Concurrent PRNG corruption | Moved to **`_Thread_local`** (auto-seeded uniquely per thread) |

## 2. Thread Execution Model

- **Native OS threads:** POSIX `pthread_create` / `pthread_join` / `pthread_detach` on Linux x86-64.
- **No silent fallback:** If `pthread_create` fails, `thread.spawn` raises `RuntimeError` — never runs the worker on the main thread or cooperative scheduler.
- **Thread-local context (`JavThreadContext`):** Holds per-thread `tid`, exception state, `try_depth`, and isolated cooperative async scheduler.
- **Worker lifecycle:** `g_active_workers` increments before calling the worker function and decrements after tearing down worker TLS (async scheduler + active exception strings).

## 3. Sendable Object Policy

Allowed across threads (`thread.channel`, `thread.spawn` args/returns):
- Primitives: `none`, `bool`, `i64`, `f64`
- Immutable ARC strings: `text` (`JavStr`, atomic refcount!)
- Thread-safe sync handles: `tmutex`, `tsem`, `tchan`

Rejected across threads with explicit `TypeError` (preventing unsynchronized mutable sharing):
- `list`, `dict`, `closure`, `cell`, `task`, cooperative `channel`/`mutex`/`semaphore`, `ptr`, `ffi_lib`, `ffi_fn`.

## 4. GC Safety Guarantee (Honest Contract)

JAV v1.2.0 does **not** implement a stop-the-world safepoint VM collector. Instead:
- GC candidate list insertion/removal (`gc_track`/`gc_untrack`) is protected by `g_gc_lock` (race-free under TSan).
- `jav_rt_gc_collect()` executes **only when no worker thread is active** (`g_active_workers == 0`), avoiding collection of objects held on another thread's native stack.
- Unreachable cycles created during parallel runs are collected deterministically after `thread.join()` or during `jav_rt_shutdown()`.
