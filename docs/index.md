# JAV v1.5.0 Documentation

Welcome to the official documentation for the **JAV Programming Language (`v1.5.0`, Linux ABI v9, Android ABI v1)**.

## Core Reference

- [Official v1.0.0 Language Specification](../LANGUAGE_SPEC.md)
- [Versioning & Compatibility Policy](compatibility-v1.md)
- [Platform Support Matrix](platform-support.md)
- [Security Model & Honest Limitations](security.md)

## Guides & Subsystems

1. [Simple English CLI Guide](cli-guide.md) — `jav run`, `jav build`, `jav test`, `jav check`, `jav format`, `jav memory`, `jav packages`, `jav install`, `jav remove`, `jav help`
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
15. [Native Standard Library](native-stdlib.md) — C11 `math`, `files`, `json`, `random`, `time`, UTF-8 `text`, `http`, `async`, `concurrency`
16. [Native HTTP/HTTPS & Security](native-http.md) — OpenSSL 3, chunked encoding, relative redirects, SSRF & DNS rebinding defense
17. [Native Cooperative Async](native-async.md) — POSIX `poll()` FIFO scheduler, parameterized `async function`s, channels/mutexes/semaphores
18. [Native ARM64 Backend (Experimental/Partial)](native-arm64.md) — Stage A AAPCS64 assembly & `x19`–`x28` regalloc
19. [Native Debugging & DWARF](native-debugging.md) — `--debug`, `.file`/`.loc`, `.cfi_startproc` unwind frames, `readelf`
20. [Native Float Registers](native-float-registers.md) — SSE2 linear-scan allocator (`%xmm8`–`%xmm15`)
21. [Native Memory Safety](native-memory-safety.md) — ASan/LSan verification & leak diagnostics
22. [Native Dictionaries](native-dictionaries.md) — `JavDict` insertion order & `true != 1`
23. [Native Multi-Module Linking](native-modules.md) — dependency graph & symbol mangling
24. [Native Register Allocation](native-register-allocation.md) — GP linear-scan allocator (`%rbx`, `%r12`–`%r15`)
25. [Native Runtime (`ABI v5`)](native-runtime.md) — `libjav_rt.a` summary
26. [Native ABI (`v5`)](native-abi.md) — tags & linking dependencies
27. [Native Optimization](native-optimization.md) — `-O0`, `-O1`, `-O2` passes
28. [Native Limitations](native-limitations.md) — feature status matrix & honest toolchain notes
29. [Example Walkthrough](examples.md) — runnable sample programs
30. [v1.3.0 Architecture](v13-architecture.md) — networking, databases, IPC & atomics overview
31. [Native Networking (`import net`)](native-networking.md) — TCP, UDP, DNS, TLS & Linux `epoll` async
32. [Native TLS](native-tls.md) — OpenSSL 3 verification, SNI, custom CA
33. [WebSocket (`import websocket`)](websocket.md) — RFC 6455 client & server upgrade
34. [Database API (`import database`)](database-api.md) — common DB/statement interface
35. [SQLite Driver (`import sqlite`)](sqlite-driver.md) — native `dlopen("libsqlite3.so.0")` driver
36. [PostgreSQL Interface (`import postgres`)](postgresql-driver.md) — probe stub (live server deferred)
37. [IPC (`import ipc`)](ipc.md) — Unix sockets, POSIX pipes & bounded shared memory
38. [Atomic Operations (`import atomic`)](atomic-operations.md) — `seq_cst` `atomic.i64`
39. [GC Thread Coordination](gc-thread-coordination.md) — active-worker deferral & pressure metrics
40. [v1.4.0 GUI Architecture](v14-architecture.md) — Qt 6.8.2 backend evaluation & ABI v9 design
41. [GUI API Reference](gui-api.md) — complete `import gui` API overview
42. [GUI Windows](gui-windows.md) — multi-window lifecycle & DPI scaling
43. [GUI Widgets](gui-widgets.md) — all 17 native widgets & parent-cascade safety
44. [GUI Layouts](gui-layouts.md) — vertical, horizontal, grid & fixed layouts
45. [GUI Events](gui-events.md) — closures, callbacks & recursion guard
46. [GUI Thread Safety](gui-thread-safety.md) — UI-thread guard & `gui.dispatch()`
47. [GUI Drawing](gui-drawing.md) — 2D `QPainter` canvas & PNG export
48. [GUI Theming](gui-theming.md) — light/dark/system themes & QSS styling
49. [GUI Packaging](gui-packaging.md) — `jav gui package` Linux desktop app bundles
50. [GUI Accessibility](gui-accessibility.md) — accessible metadata & honest Qt6 role limits
51. [v1.5.0 Android Architecture](v15-android-architecture.md) — Android backend & JNI design
52. [Android Toolchain](android-toolchain.md) — SDK/NDK/JDK/Gradle/ADB detection & doctor
53. [Android Build Pipeline](android-build.md) — `aapt2` → `javac` → `d8` → `zipalign` → `apksigner`
54. [Android Runtime](android-runtime.md) — `jav_android.h` / `jav_android_jni.c`
55. [Android JNI](android-jni.md) — `JavaVM` attach & global refs
56. [Android Lifecycle](android-lifecycle.md) — strict Activity states & guards
57. [Android UI](android-ui.md) — native View architecture (zero WebView)
58. [Android Widgets](android-widgets.md) — widget kinds `1..21`
59. [Android Layouts](android-layouts.md) — responsive layout notes
60. [Android Events](android-events.md) — callback routing
61. [Android Permissions](android-permissions.md) — explicit `jav.toml` permission aliases
62. [Android Storage](android-storage.md) — scoped storage notes
63. [Android Camera](android-camera.md) — deferred Camera2/CameraX plan
64. [Android Networking & DB Matrix](android-networking.md) — Bionic/OpenSSL/SQLite portability
65. [Android Background Work](android-background-work.md) — deferred WorkManager/services
66. [Android Packaging](android-packaging.md) — debug/release APK & honest AAB status
67. [Android Debugging](android-debugging.md) — ADB devices, install, launch & logcat
68. [Android Platform Support](android-platform-support.md) — ABIs, SDK levels & device info
