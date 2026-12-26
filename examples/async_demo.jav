# JAV v0.5.0 Async / Await example — run with: python3 jav.py run examples/async_demo.jav --engine vm

import concurrency

async function worker(name as text, delay as number, value as number) -> number
    show name + " started"
    await concurrency.sleep(delay)
    show name + " finished"
    return value * 2
end

let t1 = worker("Task A", 0.05, 10)
let t2 = worker("Task B", 0.01, 21)

let results = await concurrency.gather([t1, t2])
show "Results: " + results
show "Task A status: " + concurrency.status(t1)
show "Task B status: " + concurrency.status(t2)
