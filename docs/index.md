# JAV v0.9.0 Documentation

Welcome to the official documentation for the **JAV Programming Language (`v0.9.0`)**.

## Contents

1. [Simple English CLI Guide](cli-guide.md) — `jav run`, `jav build`, `jav test`, `jav help <cmd>`, `jav memory`
2. [Getting Started & CLI Reference](getting-started.md) — installation, REPL, VM & native commands
3. [Language Guide](language-guide.md) — syntax, types, operators, loops, functions, closures, collections, modules, errors
4. [Type System](type-system.md) — optional annotations and compatibility rules
5. [Standard Library (Interpreter/VM)](stdlib.md) — built-ins and Python-hosted stdlib
6. [Developer Tooling](tooling.md) — formatter, analyzer, test runner, local packages
7. [Bytecode Design (`JBC v1` / `v2`)](bytecode-design.md) — opcodes, `.jbc`, optimizer, verifier
8. [Memory Management & GC (VM)](memory-gc.md) — Python logical heap & mark-and-sweep GC
9. [Async/Await & Concurrency (VM)](concurrency.md) — cooperative scheduler, channels, mutexes
10. [Native Compiler](native-compiler.md) — direct x86-64 assembly backend & IR
11. [Native Ownership & ARC](native-ownership.md) — formal ownership model & verifier
12. [Native Cycle GC](native-gc.md) — Bacon-Rajan trial-deletion collector
13. [Native Exceptions](native-exceptions.md) — ARC-safe checked `try`/`catch` (no `setjmp`)
14. [Native Closures](native-closures.md) — `JavClosure` & shared mutable `JavCell`
15. [Native Standard Library](native-stdlib.md) — C11 `math`, `files`, `json`, `random`, `time`, UTF-8 `text`, `http`, `async`
16. [Native HTTP/HTTPS & Security](native-http.md) — OpenSSL 3, SSRF blocking, DNS rebinding defense, async HTTP
17. [Native Cooperative Async](native-async.md) — POSIX `poll()` scheduler & `JavTask`
18. [Native ARM64 Backend (Partial)](native-arm64.md) — AAPCS64 assembly & `x19`–`x28` regalloc
19. [Native Debugging & DWARF](native-debugging.md) — `--debug`, `.file`/`.loc`, `readelf`
20. [Native Float Registers](native-float-registers.md) — SSE2 linear-scan allocator (`%xmm8`–`%xmm15`)
21. [Native Memory Safety](native-memory-safety.md) — ASan/LSan verification & leak diagnostics
22. [Native Dictionaries](native-dictionaries.md) — `JavDict` insertion order & `true != 1`
23. [Native Multi-Module Linking](native-modules.md) — dependency graph & symbol mangling
24. [Native Register Allocation](native-register-allocation.md) — GP linear-scan allocator (`%rbx`, `%r12`–`%r15`)
25. [Native Runtime (`ABI v4`)](native-runtime.md) — `libjav_rt.a` summary
26. [Native ABI (`v4`)](native-abi.md) — tags & linking dependencies
27. [Native Optimization](native-optimization.md) — `-O0`, `-O1`, `-O2` passes
28. [Native Limitations](native-limitations.md) — feature status matrix & honest toolchain notes
29. [Example Walkthrough](examples.md) — runnable sample programs
