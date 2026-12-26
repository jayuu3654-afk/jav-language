# JAV Native ABI (`v0.9.0`, ABI v4, x86-64 & ARM64)

`JAV_RT_ABI_VERSION` is **`4`** (queried via `jav_rt_abi_version()`). ABI v3 archives are incompatible with ABI v4 because `JAV_TAG_TASK = 9` and scheduler/networking APIs were added.

## Value Tags (`jav_rt.h`)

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

## Linking Dependencies (Linux x86-64)

Standalone native executables link `-lm -lssl -lcrypto` (OpenSSL 3 for HTTPS/TLS) plus standard `libc.so.6` and `libm.so.6`. **Zero `libpython` dependency.**
