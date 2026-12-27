# JAV v1.3.0 Architecture (`ABI v8`)

## Host Toolchain & External Dependencies Audit

| Capability | Host Status | Mechanism |
|---|---|---|
| Linux `epoll` | Available (`<sys/epoll.h>`) | Async nonblocking TCP/TLS wait readiness |
| Unix Domain Sockets & Pipes | Available (`<sys/un.h>`) | Native POSIX IPC (`ipc.unix_server`, `ipc.pipe`) |
| POSIX Shared Memory | Available (`<sys/mman.h>`, `-lrt`) | Bounded `0600` shm segments (`ipc.shm_create`) |
| OpenSSL 3 TLS / SHA-1 | Available (`libssl3`, `libcrypto3`) | TLS client (`SSL_VERIFY_PEER`, SNI, hostname) + RFC 6455 WS accept hash |
| SQLite 3 | `libsqlite3.so.0` present (no `sqlite3.h`) | Native C11 runtime `dlopen("libsqlite3.so.0")` — zero `-dev` header needed |
| PostgreSQL (`libpq`) | `libpq.so.5` present (no header, no server) | Interface + `dlopen` availability probe; live server execution deferred |

## New Native Runtime Modules

- `native/runtime/src/jav_net_v13.c`: TCP/UDP/IPv4/IPv6/DNS, OpenSSL 3 TLS client, `epoll`-based nonblocking async networking, RFC 6455 WebSocket (`ws://` & `wss://` + server upgrade).
- `native/runtime/src/jav_db_ipc.c`: SQLite3 prepared-statement driver (owner-thread confined, zero SQL concatenation), PostgreSQL interface stub, Unix domain sockets, POSIX pipes, controlled POSIX shared memory.
- `native/runtime/src/jav_rt.c`: `JavAtomicI64` (`__ATOMIC_SEQ_CST`), GC deferral pressure metrics (`g_gc_deferred`).

## Backward Compatibility

All v0.1–v1.2 syntax, `.jbc` v1/v2 bytecode, `http`, `async`, `concurrency`, `ffi`, `os`, `process`, and `thread` APIs remain preserved. `JAV_RT_ABI_VERSION` bumps cleanly from `7` to `8`.
