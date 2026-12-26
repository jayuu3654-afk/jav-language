# JAV Memory Management & Garbage Collection (`v0.5.0`)

## Honest Bootstrap Note

JAV currently runs on a Python bootstrap host. Python continues to manage the underlying OS process memory. JAV's `memory/` and `jav_gc/` subsystems implement a **logical managed heap** tracking JAV object headers, references, limits, statistics, finalizers, and reachability-based garbage collection.

This abstraction is intentionally shaped so a future native runtime (C/Rust/Zig) can swap in real heap allocation without changing JAV language semantics or bytecode.

## Object Model (`memory/objects.py`)

- **Primitives (unboxed, not heap-tracked):** `nothing`, `bool`, `number` (int), `decimal` (float), `text` (str).
- **Heap-managed objects (`ObjectKind`):** `list`, `dict`, `function` (closure), `module`, `instance`, `scope`, `resource`, `task`, `future`, `channel`, `mutex`, `semaphore`.

## Logical Heap & Allocator (`memory/heap.py`, `memory/allocator.py`)

- Centralized object ID assignment and header tracking.
- Enforces configurable `MemoryLimits` (`max_objects`, `max_bytes`, `gc_threshold_objects`, `gc_threshold_bytes`, `auto_gc`), raising `JavMemoryError` when limits are exceeded.
- Guards against double-free errors.
- Tracks live/peak objects and bytes, total allocations/frees, GC cycles, collected counts, GC time, and per-category counts.

## Non-Moving Mark-and-Sweep GC (`jav_gc/mark_sweep.py`)

- Named `jav_gc/` to avoid shadowing Python's built-in `gc` module.
- **Root discovery (`memory/roots.py`):** collects active global scopes, call frames (including fast `locals` slots!), operand stack items, cached modules, and scheduler tasks.
- **Mark phase:** iterative BFS worklist (never Python recursion stack overflow), safely traversing cyclic object graphs.
- **Sweep phase:** frees unmarked non-pinned objects and invokes optional finalizers.
- Designed behind the abstract `GarbageCollector` interface so generational, incremental, or concurrent collectors can plug in later.

## Resource Cleanup (`memory/resources.py`)

- `ResourceHandle` and `ResourceRegistry` track open files, network handles, and future native resources, closing them in LIFO order and surfacing errors explicitly (never silently swallowing cleanup failures).

## CLI Diagnostics

```bash
python3 jav.py memory
python3 jav.py memory --stats
python3 jav.py memory --objects
python3 jav.py memory --gc
python3 jav.py memory --limits
```
