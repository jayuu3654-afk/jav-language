# Native Trial-Deletion Cycle Garbage Collector

JAV v0.8.0 adds a Bacon-Rajan–style **3-pass trial-deletion cycle collector** to `libjav_rt.a` (ABI v3) to reclaim unreachable cyclic reference graphs that ARC alone cannot free.

## Tracked Objects (`JavGCHeader`)

Every cyclic-capable object embeds an intrusive `JavGCHeader`:
- `JavList` (`JAV_TAG_LIST`)
- `JavDict` (`JAV_TAG_DICT`)
- `JavClosure` (`JAV_TAG_CLOSURE`)
- `JavCell` (`JAV_TAG_CELL`)

Dynamic `JavStr` values cannot contain references to other objects and are reclaimed purely by ARC.

## Collection Algorithm (`jav_rt_gc_collect()`)

1. **Trial Subtract:** Copies `refcount -> gc_refs` for every tracked candidate, then subtracts `1` for every internal candidate-to-candidate edge.
2. **Mark External Roots:** Every candidate with `gc_refs > 0` has at least one live external reference (stack slot, local variable, parameter, or live root). An iterative BFS marks it and all transitively reachable candidates as `GC_STATE_LIVE`.
3. **Collect Garbage:** Remaining `GC_STATE_NORMAL` candidates form strictly unreachable cyclic subgraphs. They are marked `GC_STATE_DYING` and unlinked from the candidate list before releasing leaf `JavStr` references and freeing container memory — preventing double-frees, re-entrant collection, and refcount corruption.

## C Runtime API

```c
int64_t    jav_rt_gc_collect(void);
JavGCStats jav_rt_gc_stats(void);
void       jav_rt_gc_enable(void);
void       jav_rt_gc_disable(void);
void       jav_rt_gc_print_stats(void);
```

## Diagnostics CLI & Env Controls

```bash
jav memory --native --stats --leaks --gc --gc-stats --objects
```

- `JAV_RT_AUTO_GC=0`: disables automatic shutdown cycle collection.
- `JAV_RT_REPORT_GC_STATS=1`: prints cycles, candidates, collected objects, last cycle ms, and total GC ms at shutdown.
- `JAV_RT_REPORT_STATS=1`: prints total allocations/frees, peak live, and live counts by category (`str`, `list`, `dict`, `closure`, `cell`).
- `JAV_RT_REPORT_LEAKS=1`: prints final live allocation counts.

## Verification

Verified via a standalone C runtime harness and compiled JAV programs under GCC **AddressSanitizer + LeakSanitizer** (`-fsanitize=address`):
- Self-referential lists and dicts reclaimed to `0` live.
- Mutual `dict <-> list` and `closure <-> cell` cycles (500 pairs = 1,000 objects) reclaimed to `0` live.
- Externally reachable cycles preserved across collection.
- Zero ASan errors and zero LSan leaks.
