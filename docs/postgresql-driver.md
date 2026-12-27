# PostgreSQL Driver Interface (`import postgres`) — JAV v1.3.0

Status: **Interface stub only (live PostgreSQL server driver deferred).**

## Honest Environment Limitation

The host environment includes the runtime library `libpq.so.5` but does **not** include `libpq-dev` headers (`libpq-fe.h`) or a running PostgreSQL server. Therefore:

- `postgres.available() -> bool` genuinely probes `dlopen("libpq.so.5")` and reports availability.
- `postgres.connect(dsn)` intentionally raises a clear `DatabaseError` stating that the live PostgreSQL protocol driver is deferred in v1.3.0.

Use `import sqlite` for working native SQL database persistence in JAV v1.3.0.
