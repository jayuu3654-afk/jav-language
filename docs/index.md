# JAV v0.8.0 Documentation

Welcome to the official documentation for the **JAV Programming Language (`v0.8.0`)**.

## Contents

1. [Simple English CLI Guide](cli-guide.md) — `jav run`, `jav build`, `jav test`, `jav help <cmd>`, `jav memory`
2. [Getting Started & CLI Reference](getting-started.md) — installation, running programs, REPL, VM & native commands
3. [Language Guide](language-guide.md) — syntax, variables, operators, conditions, loops, functions, closures, collections, modules, and error handling
4. [Type System](type-system.md) — optional type annotations, exact compatibility rules, and runtime/static validation
5. [Standard Library & Security Model](stdlib.md) — built-ins, `math`, `text`, `random`, `time`, `files`, `json`, `http`, `concurrency`
6. [Developer Tooling](tooling.md) — formatter, static analyzer, testing framework, and local package manager (`jav.toml`)
7. [Bytecode Design (`JBC v1` / `v2`)](bytecode-design.md) — instruction set, `.jbc` binary format, optimizer, and verifier rules
8. [Memory Management & GC](memory-gc.md) — Python-hosted logical heap, mark-and-sweep GC, and `jav memory`
9. [Async/Await & Concurrency](concurrency.md) — cooperative scheduler, tasks, futures, cancellation, channels, mutexes, semaphores
10. [Native Compiler](native-compiler.md) — direct x86-64 assembly backend, IR, supported subset
11. [Native Ownership & ARC](native-ownership.md) — formal ownership model, automatic `RETAIN`/`RELEASE`, verifier rules
12. [Native Cycle GC](native-gc.md) — trial-deletion cycle collector, API, `jav memory --native --gc`
13. [Native Exceptions](native-exceptions.md) — ARC-safe checked `try`/`catch` (zero `setjmp`/`longjmp`)
14. [Native Closures](native-closures.md) — `JavClosure`, `JavCell` mutable captures, calling convention
15. [Native Standard Library](native-stdlib.md) — C11 `math`, sandboxed `files`, pure-C11 `json`
16. [Native Float Registers](native-float-registers.md) — SSE2 linear-scan allocator (`%xmm8`–`%xmm15`)
17. [Native Memory Safety](native-memory-safety.md) — ASan/LSan verification, runtime stats, leak checks
18. [Native Dictionaries](native-dictionaries.md) — `JavDict` hash table, insertion order, strict `true != 1` keys
19. [Native Multi-Module Linking](native-modules.md) — dependency graph, symbol mangling, init order, cycle detection
20. [Native Register Allocation](native-register-allocation.md) — GP linear-scan allocator (`%rbx`, `%r12`–`%r15`)
21. [Native Runtime (`ABI v3`)](native-runtime.md) — `libjav_rt.a`, strings, lists, dicts, closures, GC, stdlib
22. [Native ABI (`v3`)](native-abi.md) — System V AMD64 calling convention, tags, struct layouts
23. [Native Optimization](native-optimization.md) — `-O0`, `-O1`, `-O2` passes
24. [Native Limitations](native-limitations.md) — remaining unsupported features & platform limits
25. [Example Walkthrough](examples.md) — runnable sample programs and mini-projects

Every feature documented here is implemented and tested in `v0.8.0`.
