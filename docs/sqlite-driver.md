# SQLite Driver (`import sqlite`) — JAV v1.3.0 (ABI v8)

JAV's native SQLite3 driver (`native/runtime/src/jav_db_ipc.c`) loads the system **`libsqlite3.so.0`** shared library dynamically at runtime using `dlopen()` / `dlsym()`.

## Why Dynamic Loading?

The development host provides the runtime library (`libsqlite3.so.0`) without `sqlite3-dev` headers (`sqlite3.h`). Loading via `dlopen()` keeps the native build free of header dependencies and zero Python code is used.

## Safety & Concurrency Guarantees

- Always prefer prepared statements (`db.prepare` + `bind_*`) instead of concatenating user input into SQL strings.
- Supports `INTEGER`, `REAL`, `TEXT`, `BLOB`, and `NULL` parameter binding and result columns.
- Transactions: `begin()`, `commit()`, `rollback()`.
- Owner-thread confinement: connections store `pthread_t owner_tid` and throw `DatabaseError` if accessed from another OS thread (including raw `pthread_create` threads).
- Statements retain their parent `JavDB` handle until released.
- Double-close is a safe no-op; use-after-close raises `DatabaseError`.
