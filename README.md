<p align="center">
  <img src="assets/jav-logo.svg" alt="JAV Programming Language Logo" width="128" height="128">
</p>

# JAV Programming Language — v2.2.0

**JAV** is a simple, readable, beginner-friendly general-purpose programming language with its own lexer, parser, AST, bytecode compiler & VM (`JBC v2`), intermediate representation (JAV IR), **custom x86-64 assembler + ELF64 writer + archive writer + static ELF64 linker (`native/toolchain/`)**, **freestanding zero-GCC/zero-libc core runtime with managed memory & native lists (`native/runtime_core/`, `--runtime-profile native-core`)**, standalone **Linux x86-64 native compiler (`libjav_rt.a`, ABI v9)**, **Qt 6.8.2 desktop GUI framework**, and **native Android ARM64 runtime (Android ABI v5)** — zero `eval()`/`exec()`/`pickle`, and zero Python runtime dependency in native executables or APKs.

Current version: **`v2.2.0`** — includes:
- **Freestanding Managed Memory & Native Lists (`native/runtime_core/`, `jav runtime info|memory|verify`)** — ~8 KB static Linux x86-64 `ET_EXEC` binaries built with **zero GCC, zero GNU `as`, zero GNU `ld`, and zero `libc`**: `mmap`/`munmap` allocator with `JAVMEM22` magic/stats/double-free guard, ABI v9 `JavList` (`new`, `append`, `get`/`set`, `pop`, `len`, `clear`, recursive `show`, bounds checks, direct self-cycle guard). Verified with 4-way parity (Interpreter == VM == Compatibility == `native-core`)!
- **Freestanding Native Core Runtime (`native/runtime_core/`, `--runtime-profile native-core`)** — genuine ~8 KB static Linux x86-64 `ET_EXEC` binaries built with **zero GCC, zero GNU `as`, zero GNU `ld`, and zero `libc`** (direct Linux syscalls: `write`, `exit`, `mmap`, `munmap`; ABI v9 `JavStr` layout, `i64`/`bool`/`none`/`str` printing, functions, recursion). Full stdlib/GC/exceptions/net/SQLite/Qt remain in `--runtime-profile compatibility`.
- **Custom Native Toolchain (`native/toolchain/`, `jav toolchain | assemble | link`, `jav build --toolchain jav`)** — genuine two-pass x86-64 AT&T assembler, ELF64 `ET_REL` object writer/reader, `!<arch>\n` static archive writer/reader, and static `ET_EXEC` ELF64 linker (independently verified with `readelf`, `objdump`, `ar t`, and direct Linux execution). Runtime C compilation and dynamic libc linking remain transitional (`gcc/cc`).
- **Android Hardware Abstraction Layer (`jav_android_hw.h`, `jav_android_hw.c`, Android ABI v5)** — permission state machine with request-once guard (`android_permissions`), generation-tagged camera/sensor/location handle tables with lifecycle cleanup on `onPause`/`onStop`/`onDestroy` (`android_camera`, `android_sensors`, `android_location`, `android_device`, `android_notify`), and `jav android camera check | sensors list | location check` (host ASan + NDK `arm64-v8a` build-tested; live Java-side framework wiring and device testing pending).
- **Android Native Runtime Parity (`jav_net.c`, `jav_net_v13.c`, `jav_db_ipc.c`, Android ABI v4)** — direct Bionic compilation into `libjav_app.so` (zero `jav_android_stubs.c`, zero glibc): TCP/UDP/DNS/`epoll` async, HTTP/1.1 with SSRF defense, RFC 6455 `ws://` WebSocket (pure-C SHA-1/Base64/`/dev/urandom`), Unix sockets, POSIX pipes, Android shared memory (`ASharedMemory_create` API 26+ / file-backed `mmap` fallback API 24–25), and opt-in `JAV_ANDROID_OPENSSL_DIR` / `JAV_ANDROID_SQLITE_DIR` bundling hooks.
- **Native Android UI, Closures, Lifecycle & Multi-Module Compilation (`android_ui`, `android`, `jav_android_jni.c`, Android ABI v3)** — real native Android Views via JNI (zero WebView, zero Python), generation-tagged handles, deadlock-safe `JavClosure*` callbacks & `runOnUiThread` dispatch queue, Activity lifecycle callbacks, `load_module_graph` + ARM64 `:got:` PIC closures/globals, and `jav android init <dir>` (live-verified on Android 15 `CPH2617`!).
- **Real Native Android ARM64 Execution (`android/`, Android ABI v2)** — compiles real `src/main.jav` through `Arm64AAPCS64Backend` + NDK `aarch64-linux-android<min_sdk>-clang` (`-Wl,--no-undefined`) into `lib/arm64-v8a/libjav_app.so` and registers JNI natives via `RegisterNatives`.
- **Native Desktop GUI Framework (`import gui`, Qt 6.8.2 backend via `libjav_gui_qt6.so`, ABI v9)** — windows, multi-window, 17 native widgets, 4 layouts, events & closures, UI-thread enforcement & `gui.dispatch()`, 2D `QPainter` canvas with PNG export, themes/QSS styling, dialogs, clipboard, notifications, accessibility, and `jav gui info|check|package`
- **Native Networking, TLS & Linux `epoll` Async (`import net`, ABI v8)** — POSIX TCP/UDP, IPv4/IPv6 DNS, OpenSSL 3 TLS (`SSL_VERIFY_PEER`, SNI, hostname & custom CA verification), nonblocking `epoll` async tasks
- **RFC 6455 WebSocket (`import websocket`)** — `ws://` & `wss://` client and server-side upgrade, text/binary/ping/pong/close, masking, malformed/oversize rejection
- **Database Abstraction & Native SQLite3 (`import database`, `import sqlite`, `import postgres`)** — SQLite3 loaded dynamically via `dlopen("libsqlite3.so.0")` (prepared statements, bindings, transactions, owner-thread confinement); PostgreSQL interface stub honestly deferred
- **Native IPC (`import ipc`)** — Unix domain sockets (`0600` + auto-unlink), POSIX pipes, bounded POSIX shared memory (`0600`, `-lrt`)
- **Native Atomics & GC Deferral Metrics (`import atomic`)** — `seq_cst` Sendable `atomic.i64` + `jav_rt_gc_deferred()`
- **Native OS Multithreading (`import thread`, ABI v8)** — real POSIX `pthread` threads, `pthread_mutex_t` / `pthread_cond_t` sync, Sendable-only cross-thread channels, atomic ARC, TLS exception/async/PRNG isolation, TSan-verified (0 data races!)
- Frozen **Interpreter / VM / Native** core language semantics (**mutable nested closures** + **cross-module shared mutable globals** + `true != 1`)
- **Native C FFI & Controlled Pointers (`import ffi`)**, **OS/Process/Environment/Platform/System modules**, **Static & Shared Libraries (`--target static-lib|shared-lib`)**
- **Parameterized native `async function`s** + **cooperative `concurrency` module** (distinct from OS threads — see [docs/async-vs-threads.md](docs/async-vs-threads.md))
- **Stabilized native HTTP/1.1 & HTTPS** (OpenSSL 3, chunked encoding, relative redirects, SSRF + DNS rebinding + CRLF defense)
- **ARC + Bacon-Rajan cycle GC**, **ARC-safe `try`/`catch`**, **GP + SSE2 regalloc**, **DWARF `.debug_line` + CFI + `.javdebug.json`**
- **ARM64 Stage B codegen (experimental/code-gen-only on x86-64 host)**

See [LANGUAGE_SPEC.md](LANGUAGE_SPEC.md), [CHANGELOG.md](CHANGELOG.md), [docs/android-v19-runtime.md](docs/android-v19-runtime.md), [docs/v18-android-runtime.md](docs/v18-android-runtime.md), [docs/android-v17-ui.md](docs/android-v17-ui.md), [docs/v15-android-architecture.md](docs/v15-android-architecture.md), [docs/android-toolchain.md](docs/android-toolchain.md), [docs/android-packaging.md](docs/android-packaging.md), [docs/v14-architecture.md](docs/v14-architecture.md), [docs/gui-api.md](docs/gui-api.md), and [docs/thread-safety.md](docs/thread-safety.md).

## Quick Start

```bash
# Run with default interpreter, optimized VM, or native x86-64 executable
python3 jav.py run examples/hello.jav
python3 jav.py run examples/hello.jav --engine vm --optimize
python3 jav.py run examples/hello.jav --engine native -O2

# Compile a standalone ELF64 native executable (zero Python runtime required!)
python3 jav.py build examples/hello.jav -o hello_bin -O2
./hello_bin
python3 jav.py targets
python3 jav.py inspect-ir examples/hello.jav -O2
python3 jav.py inspect-native hello_bin

# Packages (short commands — local paths / local registry only, zero install scripts)
python3 jav.py packages
python3 jav.py install ./my_pkg
python3 jav.py remove my_pkg

# Async/await & cooperative concurrency (VM)
python3 jav.py run examples/async_demo.jav --engine vm
python3 jav.py run examples/concurrency_demo.jav --engine vm

# Memory & GC diagnostics
python3 jav.py memory --stats --objects --gc --limits

# Compile to verified .jbc bytecode, inspect, verify, and execute
python3 jav.py compile examples/hello.jav --output hello.jbc --optimize
python3 jav.py verify hello.jbc
python3 jav.py disassemble hello.jbc
python3 jav.py run hello.jbc

# Developer tooling
python3 jav.py format examples/ --check
python3 jav.py analyze examples/math_test.jav --strict
python3 jav.py test examples/math_test.jav --verbose
python3 jav.py
```

## Example

```jav
let name as text = "Javed"
let age as number = 16

function add(a as number, b as number) -> number
    return a + b
end

show "Hello " + name
show "Sum: " + add(5, 10)

test "addition works"
    expect add(5, 10) to_equal 15
end
```

Classic v0.1/v0.2 syntax (`set name to "Javed"`, `function add with a, b`) remains 100% supported.

## Architecture Overview

```text
compiler/           # tokens, lexer, ast_nodes, parser, runtime, interpreter, errors
bytecode/           # JBC v1 opcodes, CodeObject, compiler, verifier, .jbc serializer, disassembler
vm/                 # stack-based Virtual Machine, frames, scopes, closures, host bridge
standard_library/   # builtins, sandbox, math, text, random, time, files, json, http
typechecker/        # optional static & runtime type validation
formatter/          # token-aware, comment-preserving code formatter
analyzer/           # zero-execution static analyzer
packages/           # local package manager (jav.toml / jav.lock.json)
testing/            # native JAV test discovery, isolation & runner
benchmarks/         # interpreter vs bytecode VM performance benchmarks
docs/               # Markdown docs + bytecode design
examples/           # runnable .jav examples + sample_data/
tests/              # pytest suite (incl. verifier & differential tests)
jav.py              # CLI & interactive multi-line REPL
main.py             # entry point wrapper
```

## Security Model

- No Python `eval()`, `exec()`, or `pickle` anywhere in the compiler, bytecode format, VM, or runtime.
- `.jbc` bytecode files include magic (`JAVB`), format version, payload length, and SHA-256 checksum; every file is statically verified (`bytecode/verifier.py`) before execution.
- File I/O (`files`, `json`) uses application-level path sandboxing (`--sandbox <dir>` or workspace/script folder), not OS container isolation.
- `http` allows only `http://`/`https://`, blocks CRLF headers, enforces timeouts (default 10s, max 120s) and a 10 MB response cap. **Native `jav_net.c`** additionally enforces full SSRF IP blocklisting, DNS rebinding mitigation, redirect hop revalidation, chunked decoding, and OpenSSL 3 TLS verification (see [docs/security.md](docs/security.md)).
- `jav.py install` never executes installation scripts and supports local paths or a configured local registry folder only.

## Running Tests & Benchmarks

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest
python3 benchmarks/benchmark_vm.py
```

## Documentation

- [Language Specification](JAV_LANGUAGE_SPECIFICATION.md)
- [Long-Term Architecture](JAV_LONG_TERM_ARCHITECTURE.md)
- [Bytecode Design (`JBC v1`)](docs/bytecode-design.md)
- [Documentation Home](docs/index.md)
- [Getting Started & CLI Reference](docs/getting-started.md)
- [Language Guide](docs/language-guide.md)
- [Type System](docs/type-system.md)
- [Standard Library & Security Model](docs/stdlib.md)
- [Developer Tooling](docs/tooling.md)
- [Example Walkthrough](docs/examples.md)
