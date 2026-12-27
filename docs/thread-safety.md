# JAV v1.4.0 Runtime Thread-Safety Contract (`ABI v9`)

| Subsystem | File(s) | Status | Guarantee |
|---|---|---|---|
| **ARC refcounts** | `jav_rt.c`, `jav_async.c`, `jav_sys.c`, `jav_thread.c`, `jav_net_v13.c`, `jav_db_ipc.c` | **Thread-safe** | Atomic `__atomic_add_fetch` / `__atomic_sub_fetch` (`ACQ_REL` on release) |
| **Allocation counters** | `jav_rt.c` | **Thread-safe** | Atomic counters + CAS peak update |
| **`atomic.i64`** | `jav_rt.c` | **Thread-safe (Sendable)** | `__ATOMIC_SEQ_CST` load/store/exchange/CAS/add/sub |
| **Exception state / `try_depth`** | `jav_rt.c` | **Thread-confined (TLS)** | `_Thread_local`; worker exceptions isolated & propagated via `join()` |
| **Cooperative async scheduler** | `jav_async.c` | **Thread-confined (TLS)** | `_Thread_local`; each OS thread owns its own isolated `poll()`/`epoll` loop |
| **PRNG (`random`)** | `jav_stdlib.c` | **Thread-confined (TLS)** | `_Thread_local` Xoshiro256** auto-seeded uniquely per thread |
| **Bacon-Rajan cycle GC** | `jav_rt.c` | **Owner-thread safe** | `g_gc_lock` protects track/untrack; `gc_collect()` defers & increments `jav_rt_gc_deferred()` while `g_active_workers > 0` |
| **`thread.mutex` / `semaphore` / `channel`** | `jav_thread.c` | **Thread-safe** | Real `pthread_mutex_t` / `pthread_cond_t`; Sendable-only channels |
| **`sqlite` / `JavDB` / `JavDBStmt`** | `jav_db_ipc.c` | **Owner-thread confined** | `pthread_equal(db->owner_tid, pthread_self())` enforced (rejects cross-thread use) |
| **`net` / `websocket` / `ipc`** | `jav_net_v13.c`, `jav_db_ipc.c` | **Thread-confined handles** | Do not share one open socket/pipe/ws concurrently without external mutex |
| **`gui` windows/widgets/layouts/canvas** | `jav_gui.c`, `jav_gui_qt6.cpp` | **UI-thread confined** | Enforced via `g_ui_thread`; cross-thread mutation raises `GUIThreadError` |
| **`gui.dispatch()` / `dispatch_after()`** | `jav_gui.c`, `jav_gui_qt6.cpp` | **Thread-safe** | Queued onto Qt6 event loop via `Qt::QueuedConnection` |
| **Cooperative `async` / `concurrency` sync** | `jav_async.c` | **Thread-confined** | Single-threaded scheduler primitives only |
| **FFI (`dlopen`/`dlsym`) & `JavPtr`** | `jav_sys.c` | **Requires external sync** | Arbitrary foreign C code runs outside JAV safety guarantees |
| **`environment.set` (`setenv`)** | `jav_sys.c` | **Not safe concurrently** | POSIX `setenv()` races with concurrent `getenv()` |
| **Cross-module `.bss` globals** | emitted `.s` | **Requires external sync** | Protect shared writes with `thread.mutex` |

Verified on Linux x86-64 with **ASan, LSan (`live=0`), and ThreadSanitizer (TSan — 0 data races)**.
