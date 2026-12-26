# JAV Native Runtime (`libjav_rt.a` — ABI v2)

Located in `native/runtime/include/jav_rt.h` and `native/runtime/src/jav_rt.c`. Compiled automatically into cached static archives (`libjav_rt.a`, `libjav_rt_debug.a`, `libjav_rt_asan.a`) and linked into every standalone executable.

## Components

- **Lifecycle & Diagnostics:** `jav_rt_abi_version()` (`2`), `jav_rt_init()`, `jav_rt_shutdown()`, `jav_rt_live_allocs()`, `jav_rt_total_allocs()`, `jav_rt_total_frees()`, `jav_rt_peak_allocs()`, `jav_rt_print_stats()`. Controlled via env vars `JAV_RT_REPORT_STATS=1` and `JAV_RT_REPORT_LEAKS=1`.
- **Strings (`JavStr`):** immutable, length-prefixed, null-terminated UTF-8 strings with reference counting. Static literals emitted into `.rodata` carry `refcount = JAV_IMMORTAL_REF` (`INT64_MAX`) and are never freed or heap-allocated.
- **Lists (`JavList`):** dynamic array of tagged `JavBox` (`tag`, `bits`) values supporting bounds checking, negative indexing, `append`, `pop_item`, `contains`, and formatting. `jav_rt_list_get` returns a `+1` retained copy for managed elements.
- **Dictionaries (`JavDict`):** open-addressing FNV-1a hash table preserving insertion order (`head`/`tail`/`prev`/`next`), tombstones, automatic resizing at 70% load factor, and strict `bool != i64` key semantics (`true != 1`).
- **Math & Safety:** floor-modulo (`jav_rt_mod_i64`, `jav_rt_mod_f64`), integer power (`jav_rt_pow_i64` checking `0 ** -1`), `abs`, division-by-zero traps.
- **I/O:** `jav_rt_show_item`, `jav_rt_show_sep`, `jav_rt_show_nl`, `jav_rt_ask`.
- **Errors:** `jav_rt_panic`, `jav_rt_panic_div_zero`, `jav_rt_panic_mod_zero`, `jav_rt_check_repeat` — print exact JAV format (`Error in <file>, line <line>:\n<msg>`) to `stderr` and exit with status `1`.

## Memory Management Strategy

JAV's Python-hosted logical heap and mark-and-sweep GC (`memory/`, `jav_gc/`) **do not** manage native executable memory. The native runtime uses its own independent strategy:
- Unboxed primitives (`i64`, `f64`, `bool`, `none`) live directly in CPU registers and stack frames (zero heap allocation).
- Static string literals live in `.rodata` with `JAV_IMMORTAL_REF`.
- Dynamic `JavStr`, `JavList`, and `JavDict` use compiler-emitted **Automatic Reference Counting (ARC)** (`native/ownership/`), guarded against NULL (`0`), immortal refs, use-after-free, and double-free traps.
- **Cyclic native GC is deferred:** unreachable cyclic object graphs (e.g., a list/dict referencing itself) are not reclaimed until process exit and are honestly reported by `JAV_RT_REPORT_LEAKS=1`.
