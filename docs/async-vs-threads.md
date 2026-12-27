# Cooperative Async/Await vs. Native OS Threads (`JAV v1.2.0`)

| Feature | Execution Model | Best For | Safe Across OS Threads? |
|---|---|---|---|
| `async function` + `await` | Single-threaded `poll()` event loop | Concurrent HTTP requests, timers, I/O | Isolated per thread |
| `import async` / `import concurrency` | Cooperative scheduler primitives | Coordinating async tasks on one thread | **No** (thread-confined) |
| `thread.spawn` / `thread.join` | Real POSIX `pthread` OS threads | CPU-bound parallel work across cores | **Yes** |
| `thread.mutex()` | Real `pthread_mutex_t` (owner-checked) | Mutual exclusion across OS threads | **Yes** |
| `thread.semaphore(n)` | Real mutex + condvar counting semaphore | Bounding concurrent OS-thread access | **Yes** |
| `thread.channel()` | Real mutex + condvar FIFO queue | Passing Sendable values between OS threads | **Yes** |

## Combining Async and Threads

Each OS thread receives its own `_Thread_local` cooperative scheduler in `jav_async.c`. Running `async`/`await` inside a worker thread never interferes with the main thread's event loop, and worker exceptions never corrupt the main thread's exception state.
