# JAV Native Ownership Model (`v0.7.0`)

This document formally specifies reference ownership for JAV's native x86-64 compiler and `libjav_rt.a` runtime.

## 1. Value Categories

| Category | IR Types | Ownership Strategy |
|---|---|---|
| `SCALAR` | `i64`, `f64`, `bool`, `none`, `void` | Unboxed, copied by value; zero reference counting |
| `IMMORTAL` | `.rodata` string literals | `refcount = JAV_IMMORTAL_REF` (`INT64_MAX`); retain/release are no-ops |
| `MANAGED` | Dynamic `str`, `list`, `dict` | Heap-allocated with `int64_t refcount`, managed by ARC |

## 2. Core Invariant: Zero-Initialized Managed Slots

Every function prologue zero-initializes all managed (`str`, `list`, `dict`) local slots to `0` (`NULL`). The runtime guarantees:
- `jav_rt_retain_val(0, tag)` is a safe no-op.
- `jav_rt_release_val(0, tag)` is a safe no-op.

This guarantees conditional initialization, loops, early returns, and overwrites can never release uninitialized pointers or double-free.

## 3. Exact Ownership Rules

1. **Producers returning `+1 OWNED`:** `STR_CONCAT`, `STR_REPEAT`, `STR_GET`, `STR_UPPER`, `STR_LOWER`, `STR_TRIM`, `TO_TEXT`, `TYPE_OF`, `ASK`, `LIST_NEW`, `LIST_POP`, `DICT_NEW`, `DICT_KEYS`, `DICT_VALUES`, and any refcounted `CALL` return.
   - Before writing a new `+1 OWNED` value into slot `dst`, emit `RELEASE dst` so previous iteration/branch values are freed immediately.
2. **Copy / Assignment (`COPY dst = src`):**
   - `RETAIN src` **first** (prevents use-after-free on self-assignment `set x to x`).
   - `RELEASE dst` (frees prior owned value in `dst`).
   - `COPY dst = src`.
3. **Function Parameters (Caller-Owned / Callee-Borrowed):**
   - Incoming parameter slots are borrowed aliases (`BORROWED`). The callee must **not** release parameter slots on exit.
   - Copying a parameter into a local owned slot automatically retains it via Rule 2.
4. **Function Returns (`RET slot`):**
   - If the return type is managed, emit `RETAIN slot` **before** releasing all owned local slots (transfers `+1 OWNED` reference to caller safely even when returning a local or parameter!).
   - Release all non-parameter owned local slots before executing `RET`.
5. **Containers (`LIST_APPEND`, `LIST_SET`, `DICT_SET`):**
   - Containers retain inserted keys/values and release overwritten or removed values when freed.
6. **Container Reads (`LIST_GET`, `DICT_GET`):**
   - Return a `+1` retained reference (or borrowed-then-retained via Rule 2) so reading from a list/dict then mutating/releasing the container cannot leave a dangling pointer!
7. **Error / Panic Paths:**
   - Explicit `PANIC` terminates the process after printing the formatted JAV error to `stderr` (exit status `1`). OS reclaims process memory on termination; future catchable native exceptions will emit unwinding cleanup pads.

## 4. Cyclic Reference Limitation

Reference counting alone cannot reclaim unreachable **cyclic** object graphs (for example, a list appended to itself or two dictionaries referencing each other).
- In `v0.7.0`, native executables use deterministic Automatic Reference Counting (ARC) with **no native cyclic GC yet**.
- Acyclic strings, lists, and dictionaries (including nested trees of arbitrary depth) are reclaimed deterministically with **0 leaked bytes**, verified under AddressSanitizer + LeakSanitizer.
- Self-referential or mutually-referential native lists/dicts will remain live until process exit (`jav memory --native --leaks` reports any remaining allocations honestly).
