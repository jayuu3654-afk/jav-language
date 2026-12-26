# JAV v0.7.0 Documentation

Welcome to the official documentation for the **JAV Programming Language (`v0.7.0`)**.

## Contents

1. [Getting Started & CLI Reference](getting-started.md) — installation, running programs, REPL, VM & native commands
2. [Language Guide](language-guide.md) — syntax, variables, operators, conditions, loops, functions, closures, collections, modules, and error handling
3. [Type System](type-system.md) — optional type annotations, exact compatibility rules, and runtime/static validation
4. [Standard Library & Security Model](stdlib.md) — built-ins, `math`, `text`, `random`, `time`, `files`, `json`, `http`, `concurrency`, and safety limitations
5. [Developer Tooling](tooling.md) — formatter, static analyzer, testing framework, and local package manager (`jav.toml`)
6. [Bytecode Design (`JBC v1` / `v2`)](bytecode-design.md) — instruction set, `.jbc` binary format, optimizer, and verifier rules
7. [Memory Management & GC](memory-gc.md) — object model, logical heap, mark-and-sweep GC, resource cleanup, and `jav memory`
8. [Async/Await & Concurrency](concurrency.md) — cooperative scheduler, tasks, futures, cancellation, channels, mutexes, semaphores, and async HTTP
9. [Native Compiler](native-compiler.md) — direct x86-64 assembly backend, IR, supported subset, CLI
10. [Native Ownership & ARC](native-ownership.md) — formal ownership model, automatic `RETAIN`/`RELEASE`, verifier rules
11. [Native Memory Safety](native-memory-safety.md) — ASan/LSan verification, runtime stats, leak checks, cyclic limitation
12. [Native Dictionaries](native-dictionaries.md) — `JavDict` hash table, insertion order, strict `true != 1` keys
13. [Native Multi-Module Linking](native-modules.md) — dependency graph, symbol mangling, init order, cycle detection
14. [Native Register Allocation](native-register-allocation.md) — linear-scan allocator (`%rbx`, `%r12`–`%r15`), spilling, benchmarks
15. [Native Runtime](native-runtime.md) — `libjav_rt.a` (ABI v2), strings, lists, dicts, errors, and stats
16. [Native ABI](native-abi.md) — System V AMD64 calling convention, value tags, struct layouts
17. [Native Optimization](native-optimization.md) — `-O0`, `-O1`, `-O2` passes
18. [Native Limitations](native-limitations.md) — unsupported features, platform & cyclic GC limits
19. [Example Walkthrough](examples.md) — runnable sample programs and mini-projects

Every feature documented here is implemented and tested in `v0.7.0`.
