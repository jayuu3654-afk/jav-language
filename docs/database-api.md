# Database Abstraction (`import database`) — JAV v1.3.0 (ABI v8)

JAV separates its database API from individual database drivers using common handles:

- `JavDB` (`JAV_TAG_DB = 23`): connection handle with owner-thread confinement and use-after-close checks.
- `JavDBStmt` (`JAV_TAG_DB_STMT = 24`): prepared statement retaining its parent connection so statements cannot dangle.

## Operations

- `db.execute(sql)` — run DDL/DML SQL
- `db.prepare(sql) -> db_stmt` — create parameterized prepared statement
- `db.query(sql) -> list[dict]` — execute query and return rows as dictionaries
- `db.begin()`, `db.commit()`, `db.rollback()` — explicit transactions
- `db.busy_timeout(ms)` — lock retry wait in milliseconds
- `db.close()`, `db.is_closed()`
- Statement methods: `bind_i64`, `bind_f64`, `bind_text`, `bind_blob`, `bind_null`, `execute`, `query`, `reset`, `finalize`

Current drivers:
- **SQLite3** (`import sqlite`) — implemented natively via `dlopen("libsqlite3.so.0")`.
- **PostgreSQL** (`import postgres`) — interface stub probing `libpq.so.5`; live server execution deferred.
