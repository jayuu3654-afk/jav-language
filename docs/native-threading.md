# JAV v1.2.0 Native Multithreading Guide (`import thread`)

JAV v1.2.0 adds real OS-level parallel execution via POSIX `pthread` on Linux x86-64 (**ABI v7**), completely distinct from cooperative `async`/`await`.

## Quick Example

```jav
import thread

function work(n as number) -> number
    return n * n
end

set t1 to thread.spawn(work, 10)
set t2 to thread.spawn(work, 20)
let r1 as number = thread.join(t1)
let r2 as number = thread.join(t2)
show r1 + r2   # 500
```

## API

- `thread.spawn(worker_fn[, sendable_arg]) -> thread` (never falls back to main thread on failure!)
- `thread.join(handle) -> value` (rejects self-join, double-join, join-after-detach; rethrows worker exceptions)
- `thread.detach(handle) -> bool`
- `thread.is_alive(handle) -> bool`
- `thread.current_id() -> number`
- `thread.sleep(milliseconds)`
- `thread.mutex()` → `m.acquire()`, `m.try_acquire()`, `m.release()` (real `pthread_mutex_t`, owner-checked)
- `thread.semaphore([initial])` → `s.acquire()`, `s.release()`, `s.available()` (real `pthread_cond_t`)
- `thread.channel()` → `ch.send(v)`, `ch.receive()`, `ch.try_receive()`, `ch.close()`, `ch.is_closed()` (Sendable-only FIFO)

## Sendable Values

Allowed across threads: `none`, `bool`, `i64`, `f64`, `text` (atomic ARC), `thread_mutex`, `thread_semaphore`, `thread_channel`.
Rejected with `TypeError`: `list`, `dict`, `closure`, `cell`, `task`, cooperative sync handles, `ptr`, `ffi_lib`, `ffi_fn`.
