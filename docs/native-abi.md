# JAV Native ABI (`v1.3.0`, ABI v8, x86-64 & ARM64)

`JAV_RT_ABI_VERSION` is **`8`** (queried via `jav_rt_abi_version()` and `jav_lib_abi_version()`). ABI v7 archives are incompatible with ABI v8 because `JAV_TAG_ATOMIC_I64..SHM (20..26)` and `jav_rt_gc_deferred()` were added, and `-lrt` is required for POSIX shared memory.

| Constant | Value | IR Type | Representation |
|---|---|---|---|
| `JAV_TAG_NONE` .. `JAV_TAG_FFI_FN` | `0` .. `15` | (unchanged) | Atomic ARC where refcounted |
| `JAV_TAG_THREAD` | `16` | `thread` | `JavThreadHandle*` (POSIX `pthread_t`, atomic ARC) |
| `JAV_TAG_TMUTEX` | `17` | `tmutex` | `JavTMutex*` (`pthread_mutex_t`, owner-checked) |
| `JAV_TAG_TSEM` | `18` | `tsem` | `JavTSem*` (`pthread_cond_t` counting sem) |
| `JAV_TAG_TCHAN` | `19` | `tchan` | `JavTChan*` (Sendable-only FIFO channel) |
| `JAV_TAG_ATOMIC_I64` | `20` | `atomic_i64` | `JavAtomicI64*` (`__ATOMIC_SEQ_CST`, Sendable) |
| `JAV_TAG_SOCKET` | `21` | `socket` | `JavSocket*` (TCP/UDP/TLS/Unix socket) |
| `JAV_TAG_WS` | `22` | `websocket` | `JavWebSocket*` (RFC 6455 WebSocket) |
| `JAV_TAG_DB` | `23` | `database` | `JavDB*` (SQLite3 connection, owner-thread confined) |
| `JAV_TAG_DB_STMT` | `24` | `db_stmt` | `JavDBStmt*` (prepared statement, retains `JavDB`) |
| `JAV_TAG_IPC_PIPE` | `25` | `pipe` | `JavIpcPipe*` (POSIX pipe) |
| `JAV_TAG_SHM` | `26` | `shm` | `JavShm*` (bounded POSIX shared memory) |

## Linking Dependencies (Linux x86-64)

Links **`-pthread -lm -lssl -lcrypto -ldl -lrt`** plus `libc.so.6` (dynamically loads `libsqlite3.so.0` when `sqlite.open()` is called). **Zero `libpython` dependency.**
