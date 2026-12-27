# Inter-Process Communication (`import ipc`) — JAV v1.3.0 (ABI v8)

Native Linux IPC primitives in `native/runtime/src/jav_db_ipc.c`:

## 1. Unix Domain Sockets

- `ipc.unix_server(path) -> socket` (binds with `chmod 0600`, unlinks stale path before bind, auto-unlinks on `close()` / release)
- `ipc.unix_connect(path[, timeout_sec]) -> socket`
- Reuses standard `JavSocket` methods (`accept`, `send`, `receive`, `close`).

## 2. POSIX Pipes

- `ipc.pipe() -> pipe` (`FD_CLOEXEC`)
- Methods: `write(text)`, `read([max_bytes])` (returns `""` on EOF), `close_read()`, `close_write()`, `close()`.

## 3. Bounded POSIX Shared Memory (`-lrt`)

- `ipc.shm_create(name, size) -> shm` (`shm_open` with `0600` mode, `1..64 MB` size limit)
- `ipc.shm_open(name, size) -> shm`
- `ipc.shm_unlink(name) -> bool`
- Methods: `size()`, `write_i64(offset, val)`, `read_i64(offset)`, `write_text(offset, text)`, `read_text(offset, len)`, `close()`.
- Names must start with `/` and contain no additional slashes. All reads/writes are strictly bounds-checked and raise `IPCError` on out-of-bounds offsets or closed segments.
