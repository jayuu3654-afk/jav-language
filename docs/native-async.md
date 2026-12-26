# Native Cooperative Async/Await (`jav_async.c`)

JAV v0.9.0 implements a cooperative single-threaded task scheduler using POSIX `poll()` over nonblocking file descriptors and monotonic timers.

> **Important:** This is **cooperative concurrency** (interleaved nonblocking I/O and timers), **not** parallel multi-core OS multithreading.

## API (`import async`, `import http`)

- `http.get_async(url[, headers[, timeout]]) -> task`
- `http.post_async(url, body[, headers[, timeout]]) -> task`
- `async.sleep(seconds) -> task`
- `await task` (drives the event loop cooperatively until `task` finishes)
- `async.cancel(task)` (closes sockets, frees resources, sets state `CANCELLED = 4`)
- `async.state(task) -> number` (`0=PENDING`, `1=RUNNING`, `2=COMPLETED`, `3=FAILED`, `4=CANCELLED`)
- `async.is_done(task) -> bool`
- `async.step()`, `async.drain()`

## Verified Nonblocking Overlap

Three concurrent `150 ms` `http.get_async` requests against a local test server completed in **`153.16 ms`** (vs ~`450 ms` serially), with `live=0` and zero ASan/LSan leaks at shutdown.

## Memory & GC Integration

`JavTask` (`JAV_TAG_TASK = 9`) embeds `JavGCHeader`, participating in both ARC and the Bacon-Rajan trial-deletion cycle GC. Cancelled and completed tasks are immediately unlinked from the scheduler queue so they are reclaimed promptly.
