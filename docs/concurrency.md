# JAV Async/Await & Concurrency (`v0.5.0`)

## Model Overview

JAV `v0.5.0` implements **cooperative single-threaded concurrency** on the Bytecode VM (`--engine vm`).

- Tasks interleave cooperatively at `await` points (timers, channels, mutexes, semaphores, tasks, and non-blocking async HTTP futures).
- **Important limitation:** Cooperative async concurrency is **not** multi-core parallel CPU execution. A future native runtime will implement `concurrency/threading_interface.py` (`NativeThreadBackend`).

## Syntax

```jav
import concurrency

async function fetch_value(delay as number, val as number) -> number
    await concurrency.sleep(delay)
    return val * 2
end

let t1 = fetch_value(0.05, 10)
let t2 = fetch_value(0.01, 21)

let results = await concurrency.gather([t1, t2])
show results   # [20, 42]
```

## Concurrency Module (`import concurrency`)

- **Tasks & timers:** `sleep(seconds)`, `gather(list)`, `cancel(task, reason)`, `status(task)`, `is_cancelled(task)`, `result(task)`
- **Channels:** `channel(capacity = 0)` (0 = unbounded), `send(ch, val)`, `try_send(ch, val)`, `receive(ch)`, `try_receive(ch)`, `close(ch)`
- **Synchronization:** `mutex()`, `lock(m)`, `unlock(m)`, `semaphore(initial = 1)`, `acquire(s)`, `release(s)`
- **Non-blocking HTTP:** `http_get(url, headers, timeout)`, `http_post(url, body, headers, timeout)` (runs blocking `urllib` on a background daemon thread returning a `JavFuture` so the VM scheduler keeps running other tasks!).

## Deadlock & Error Handling

- Exceptions thrown inside an `async function` are captured on the `JavTask` and re-raised at the caller's `await` point (catchable by `try ... catch`).
- Cancelled tasks raise `JavCancelledError`.
- If all remaining tasks are blocked with no ready tasks, timers, or pending external I/O, the scheduler fails the waiting tasks cleanly with a deadlock `JavRuntimeError`.
