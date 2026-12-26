# JAV v0.5.0 Documentation

Welcome to the official documentation for the **JAV Programming Language (`v0.5.0`)**.

## Contents

1. [Getting Started & CLI Reference](getting-started.md) — installation, running programs, REPL, VM & `.jbc` commands
2. [Language Guide](language-guide.md) — syntax, variables, operators, conditions, loops, functions, closures, collections, modules, and error handling
3. [Type System](type-system.md) — optional type annotations, exact compatibility rules, and runtime/static validation
4. [Standard Library & Security Model](stdlib.md) — built-ins, `math`, `text`, `random`, `time`, `files`, `json`, `http`, `concurrency`, and safety limitations
5. [Developer Tooling](tooling.md) — formatter, static analyzer, testing framework, and local package manager (`jav.toml`)
6. [Bytecode Design (`JBC v1` / `v2`)](bytecode-design.md) — instruction set, `.jbc` binary format, optimizer, and verifier rules
7. [Memory Management & GC](memory-gc.md) — object model, logical heap, mark-and-sweep GC, resource cleanup, and `jav memory`
8. [Async/Await & Concurrency](concurrency.md) — cooperative scheduler, tasks, futures, cancellation, channels, mutexes, semaphores, and async HTTP
9. [Example Walkthrough](examples.md) — runnable sample programs and mini-projects

Every feature documented here is implemented and tested in `v0.5.0`.
