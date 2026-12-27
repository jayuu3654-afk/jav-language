# JAV v1.1.0 Runtime Thread-Safety Audit

This document defines the honest concurrency contract for every subsystem inside `libjav_rt.a` (**ABI v6**) in preparation for future native multithreading (v1.2+).

> **Important:** JAV v1.1.0 does **not** enable parallel multi-core OS threading. Native execution remains single-threaded with cooperative `poll()` async scheduling.

## Subsystem Classification

| Subsystem | File(s) | Classification | Notes |
|---|---|---|---|
| **ARC refcounts** (`JavStr`, `JavList`, `JavDict`, `JavClosure`, `JavCell`, `JavTask`, `JavPtr`, etc.) | `jav_rt.c` | **Thread-confined** | Non-atomic `refcount++`/`--`; safe on single scheduler thread only |
| **Bacon-Rajan cycle GC** | `jav_rt.c` | **Not yet safe for concurrent execution** | Global intrusive doubly-linked list `g_gc_head`/`g_gc_tail` and `g_gc_in_progress` |
| **Exception state** | `jav_rt.c` | **Thread-confined** | Global `g_has_exc`, `g_try_depth`, `g_exc_type`, `g_exc_msg` (needs `_Thread_local` in v1.2) |
| **Async `poll()` scheduler** | `jav_async.c` | **Thread-confined** | Single global `g_tasks` array; cooperative FIFO stepping |
| **Channels / Mutexes / Semaphores** | `jav_async.c` | **Thread-confined** | Cooperative task-waiter primitives, **not** OS-thread locks |
| **FFI library handles (`dlopen`/`dlclose`)** | `jav_sys.c` | **Requires external synchronization** | Refcounted wrapper; parent retained by every `JavFfiFn` |
| **Opaque native pointers (`JavPtr`)** | `jav_sys.c` | **Requires external synchronization** | Ownership/freed flags checked per call on calling thread |
| **Child process execution (`fork`/`execvp`)** | `jav_sys.c` | **Safe per call (single-threaded)** | Uses `poll()` + `waitpid()` with zero shell invocation |
| **Environment variables (`getenv`/`setenv`)** | `jav_sys.c` | **Not safe for concurrent mutation** | POSIX `setenv()` is not thread-safe alongside `getenv()` |
| **HTTP / OpenSSL 3 TLS** | `jav_net.c` | **Thread-confined** | Per-request `SSL_CTX*`/`SSL*` isolated; global OpenSSL init is thread-safe |
| **PRNG (`random`)** | `jav_stdlib.c` | **Thread-confined** | Global Xoshiro256** state; `random.secure_int` reads `/dev/urandom` |
| **Cross-module globals (`.bss`)** | emitted `.s` | **Not yet safe for concurrent mutation** | Direct RIP-relative `.quad` loads/stores with ARC retain/release |

## v1.2 Multithreading Prerequisites

1. Move exception state and PRNG state to `_Thread_local`.
2. Switch `refcount` to atomic refcounts (or per-thread heaps with message passing).
3. Protect `g_gc_head`/`g_gc_tail` and stop-the-world safepoints, or adopt per-actor heaps.
4. Keep cooperative `JavChannel`/`JavMutex`/`JavSemaphore` distinct from future OS-thread sync primitives.
