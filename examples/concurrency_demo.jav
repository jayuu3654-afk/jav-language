# Producer-consumer with channels and cooperative mutex — run with: python3 jav.py run examples/concurrency_demo.jav --engine vm

import concurrency

let ch = concurrency.channel(2)
let lock = concurrency.mutex()

async function producer(count as number) -> bool
    let i = 1
    while i is at most count
        await concurrency.send(ch, i * 10)
        set i to i + 1
    end
    concurrency.close(ch)
    return true
end

async function consumer() -> list
    let received = []
    while true
        let item = await concurrency.receive(ch)
        if item is nothing
            stop
        end
        await concurrency.lock(lock)
        append with received, item
        concurrency.unlock(lock)
    end
    return received
end

let p = producer(5)
let c = consumer()

let values = await c
await p
show "Consumed: " + values
