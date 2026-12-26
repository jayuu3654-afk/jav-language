# Native Memory Safety & Diagnostics

JAV v0.7.0 combines compile-time ownership verification with runtime allocation tracking and AddressSanitizer/LeakSanitizer testing.

## Safety Layers

1. **Compile-time ARC insertion (`native/ownership/retain_release.py`):**
   - Inserts explicit `RETAIN` and `RELEASE` IR instructions for `str`, `list`, and `dict` values.
   - Retain-before-release on assignment handles self-assignment safely.
   - Pre-releases destination slots before producer instructions so loop temporaries are freed each iteration.
2. **Compile-time ownership verifier (`native/ownership/verifier.py`):**
   - Rejects `RETAIN`/`RELEASE` on non-managed slots.
   - Rejects `RELEASE` on borrowed function parameters.
   - Rejects owned-producer destination/argument aliasing (except `CALL`).
   - Requires every `RET` block to release all owned managed slots.
3. **Prologue zero-initialization (`x86_64_sysv.py`):**
   - All owned managed spill slots are initialized to `0` (`NULL`) before the function body executes, so early-return `RELEASE` calls on untaken branches are safe no-ops.
4. **Runtime traps (`native/runtime/src/jav_rt.c`):**
   - Detects `refcount <= 0` on retain (use-after-free) and release (double-free) and traps via `jav_rt_panic`.
   - Tracks `g_live_str`, `g_live_list`, `g_live_dict`, `g_total_allocs`, `g_total_frees`, and `g_peak_allocs`.
5. **AddressSanitizer & LeakSanitizer (`sanitize_address=True`):**
   - Builds and links a cached `libjav_rt_asan.a` with `-fsanitize=address -fno-omit-frame-pointer`.
   - Tested on Linux x86-64 (`gcc 14.2.0`): verified **0 ASan errors** and **0 LSan leaks** on string, list, dict resize, nested container, multi-module, and C runtime remove/clear/tombstone stress tests.
   - Note: Valgrind and `gdb` are not installed in this environment and were **not** run.

## Diagnostics CLI

```bash
python jav.py memory --native --stats --leaks --objects
```

Runtime environment variables supported by every compiled native executable:
- `JAV_RT_REPORT_STATS=1`: prints total allocations, frees, peak live objects, and final live counts by category.
- `JAV_RT_REPORT_LEAKS=1`: prints final live object counts at shutdown.

These diagnostics strictly report **native executable heap allocations** and are separate from Python's logical heap (`jav memory`), static `.rodata` string literals (`JAV_IMMORTAL_REF`), and OS RSS.

## Cyclic Reference Limitation

Reference counting alone cannot reclaim unreachable cyclic graphs (e.g., a native list or dict referencing itself). **Native cycle collection is not implemented in v0.7.0.** Acyclic graphs are deterministically freed to `0` live objects; cyclic graphs will remain alive until process exit and will be reported by `JAV_RT_REPORT_LEAKS=1`.
