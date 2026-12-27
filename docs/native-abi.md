# JAV Native ABI (`v1.2.0`, ABI v7, x86-64 & ARM64)

`JAV_RT_ABI_VERSION` is **`7`** (queried via `jav_rt_abi_version()` and `jav_lib_abi_version()`). ABI v6 archives are incompatible with ABI v7 because refcounts became atomic, TLS exception/scheduler/PRNG state was introduced, `JAV_TAG_THREAD..TCHAN (16..19)` were added, and `-pthread` is required.

| Constant | Value | IR Type | Representation |
|---|---|---|---|
| `JAV_TAG_NONE` .. `JAV_TAG_FFI_FN` | `0` .. `15` | (unchanged) | Atomic ARC where refcounted |
| `JAV_TAG_THREAD` | `16` | `thread` | `JavThreadHandle*` (POSIX `pthread_t`, atomic ARC) |
| `JAV_TAG_TMUTEX` | `17` | `tmutex` | `JavTMutex*` (`pthread_mutex_t`, owner-checked) |
| `JAV_TAG_TSEM` | `18` | `tsem` | `JavTSem*` (`pthread_cond_t` counting sem) |
| `JAV_TAG_TCHAN` | `19` | `tchan` | `JavTChan*` (Sendable-only FIFO channel) |

## Linking Dependencies (Linux x86-64)

Links **`-pthread -lm -lssl -lcrypto -ldl`** plus `libc.so.6`. **Zero `libpython` dependency.**
