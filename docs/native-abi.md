# JAV Native ABI (`v1.1.0`, ABI v6, x86-64 & ARM64)

`JAV_RT_ABI_VERSION` is **`6`** (queried via `jav_rt_abi_version()` and `jav_lib_abi_version()` in compiled libraries). ABI v5 archives are incompatible with ABI v6 because `JAV_TAG_PTR (13)`, `JAV_TAG_FFI_LIB (14)`, and `JAV_TAG_FFI_FN (15)` were added and `-ldl` is required.

| Constant | Value | IR Type | Representation |
|---|---|---|---|
| `JAV_TAG_NONE` | `0` | `none` | `0` |
| `JAV_TAG_BOOL` | `1` | `bool` | `0` or `1` |
| `JAV_TAG_I64` | `2` | `i64` | signed 64-bit integer |
| `JAV_TAG_F64` | `3` | `f64` | IEEE-754 double |
| `JAV_TAG_STR` | `4` | `str` | `JavStr*` (ARC) |
| `JAV_TAG_LIST` | `5` | `list` | `JavList*` (ARC + GC) |
| `JAV_TAG_DICT` | `6` | `dict` | `JavDict*` (ARC + GC) |
| `JAV_TAG_CLOSURE` | `7` | `closure` | `JavClosure*` (ARC + GC) |
| `JAV_TAG_CELL` | `8` | `cell` | `JavCell*` (ARC + GC) |
| `JAV_TAG_TASK` | `9` | `task` | `JavTask*` (ARC + GC) |
| `JAV_TAG_CHANNEL` | `10` | `channel` | `JavChannel*` (ARC + GC) |
| `JAV_TAG_MUTEX` | `11` | `mutex` | `JavMutex*` (ARC + GC) |
| `JAV_TAG_SEM` | `12` | `semaphore` | `JavSemaphore*` (ARC + GC) |
| `JAV_TAG_PTR` | `13` | `pointer` | `JavPtr*` (ARC + GC, ownership + bounds checks) |
| `JAV_TAG_FFI_LIB` | `14` | `ffi_lib` | `JavFfiLib*` (ARC + GC, `dlopen`) |
| `JAV_TAG_FFI_FN` | `15` | `ffi_fn` | `JavFfiFn*` (ARC + GC, validated sig) |

## Linking Dependencies (Linux x86-64)

Links `-lm -lssl -lcrypto -ldl` plus `libc.so.6`. **Zero `libpython` dependency.**
