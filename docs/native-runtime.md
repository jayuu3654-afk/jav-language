# JAV Native Runtime (`libjav_rt.a`)

Located in `native/runtime/include/jav_rt.h` and `native/runtime/src/jav_rt.c`. Compiled automatically into a cached static archive (`native/runtime/build/libjav_rt.a`) and linked into every standalone executable.

## Components

- **Lifecycle:** `jav_rt_init()`, `jav_rt_shutdown()`, `jav_rt_live_allocs()`.
- **Strings (`JavStr`):** immutable, length-prefixed, null-terminated UTF-8 strings with reference counting. Static literals emitted into `.rodata` carry `refcount = JAV_IMMORTAL_REF` (`INT64_MAX`) and are never freed or heap-allocated.
- **Lists (`JavList`):** dynamic array of tagged `JavBox` (`tag`, `bits`) values supporting bounds checking, negative indexing, `append`, `pop_item`, `contains`, and formatting.
- **Math & Safety:** floor-modulo (`jav_rt_mod_i64`, `jav_rt_mod_f64`), integer power (`jav_rt_pow_i64` checking `0 ** -1`), `abs`, division-by-zero traps.
- **I/O:** `jav_rt_show_item`, `jav_rt_show_sep`, `jav_rt_show_nl`, `jav_rt_ask`.
- **Errors:** `jav_rt_panic`, `jav_rt_panic_div_zero`, `jav_rt_panic_mod_zero`, `jav_rt_check_repeat` — print exact JAV format (`Error in <file>, line <line>:\n<msg>`) to `stderr` and exit with status `1`.

## Memory Management Strategy

JAV's Python-hosted logical heap and mark-and-sweep GC (`memory/`, `jav_gc/`) **do not** manage native executable memory. The native runtime uses its own independent strategy:
- Unboxed primitives (`i64`, `f64`, `bool`, `none`) live directly in CPU registers and stack frames (zero heap allocation).
- Static string literals live in `.rodata` with `JAV_IMMORTAL_REF`.
- Dynamic strings and lists use explicit reference counting (`jav_rt_str_retain/release`, `jav_rt_list_retain/release`) with double-free detection (`refcount <= 0` panics cleanly).
- Note: automatic scope-exit retain/release emission inside arbitrary control-flow graphs and a native mark-and-sweep GC for cyclic native lists are **not yet implemented** (planned for a future milestone).
