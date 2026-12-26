# JAV Native Runtime (`libjav_rt.a` — ABI v3)

Located in `native/runtime/include/jav_rt.h`, `native/runtime/src/jav_rt.c`, and `native/runtime/src/jav_stdlib.c`. Compiled automatically into cached static archives (`libjav_rt.a`, `libjav_rt_debug.a`, `libjav_rt_asan.a`) and linked into every standalone executable.

## Components

- **Lifecycle & Diagnostics:** `jav_rt_abi_version()` (`3`), `jav_rt_init()`, `jav_rt_shutdown()`, `jav_rt_live_{allocs,str,list,dict,closure,cell}()`, `jav_rt_total_{allocs,frees}()`, `jav_rt_peak_allocs()`, `jav_rt_print_stats()`.
- **Trial-Deletion Cycle GC:** `jav_rt_gc_collect()`, `jav_rt_gc_stats()`, `jav_rt_gc_enable()`, `jav_rt_gc_disable()`, `jav_rt_gc_print_stats()`. Tracks `JavList`, `JavDict`, `JavClosure`, and `JavCell` via intrusive `JavGCHeader`.
- **Exception Handling (zero `setjmp`/`longjmp`):** `jav_rt_try_push/pop()`, `jav_rt_exc_{has,message,type,clear,set,rethrow}()`.
- **Strings (`JavStr`):** immutable refcounted UTF-8 strings (`.rodata` literals carry `JAV_IMMORTAL_REF`), plus `starts_with`, `ends_with`, `replace`, `split`, `join`, `to_i64`, `to_f64`.
- **Lists (`JavList`) & Dictionaries (`JavDict`):** dynamic array and insertion-ordered open-addressing FNV-1a hash table (`true != 1` distinct keys).
- **Closures (`JavClosure`) & Capture Cells (`JavCell`):** GC-tracked heap closures with shared mutable cell boxes.
- **Native Stdlib (`jav_stdlib.c`):** `math` (`libm`), sandboxed POSIX `files`, and pure-C11 recursive-descent `json` with circular-reference detection.
- **Environment Flags:** `JAV_RT_REPORT_STATS=1`, `JAV_RT_REPORT_LEAKS=1`, `JAV_RT_REPORT_GC_STATS=1`, `JAV_RT_AUTO_GC=0`, `JAV_SANDBOX_ROOT=<dir>`.
