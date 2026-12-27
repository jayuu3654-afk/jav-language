# JAV v1.3.0 GC Thread Coordination Guarantees

## Current Honest Contract

JAV v1.3.0 keeps the race-free **owner-thread-safe Bacon-Rajan cycle collector** introduced in v1.2.0 and adds **measurable deferral pressure tracking**:

- `gc_track` and `gc_untrack` are protected by `pthread_mutex_t g_gc_lock` (TSan-clean).
- While worker threads are active (`g_active_workers > 0`), `jav_rt_gc_collect()` **never** scans or frees another thread's live native stack references; instead it atomically increments `g_gc_deferred` and returns `0`.
- `jav_rt_gc_deferred()` exposes the exact count of deferred collection attempts for diagnostics (`jav_rt_gc_print_stats()`).
- Once workers join (`g_active_workers == 0`), `jav_rt_gc_collect()` and `jav_rt_shutdown()` reclaim all unreachable cyclic graphs safely.

## What Is NOT Claimed

- JAV v1.3.0 does **not** implement preemptive stop-the-world safepoints across native machine-code loops.
- Unreachable cycles created continuously inside a never-joining worker thread remain allocated until the worker exits or a safe point is reached.
