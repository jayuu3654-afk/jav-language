<p align="center">
  <img src="assets/jav-logo.svg" alt="JAV Programming Language Logo" width="128" height="128">
</p>

# JAV Programming Language — v1.0.0 (Stable Release)

**JAV** is a simple, readable, beginner-friendly general-purpose programming language with its own lexer, parser, AST, bytecode compiler & VM (`JBC v2`), intermediate representation (JAV IR), and standalone **Linux x86-64 native compiler (`libjav_rt.a`, ABI v5)** — zero `eval()`/`exec()`/`pickle`, and zero Python runtime dependency in native executables.

Current version: **`v1.1.0`** — includes:
- Frozen **Interpreter / VM / Native** core language semantics (**mutable nested closures** + **cross-module shared mutable globals** + `true != 1`)
- **Native C FFI & Controlled Pointers (`import ffi`, ABI v6)** — `dlopen`/`dlsym`, validated signatures, bounds- & ownership-checked buffers (zero `libffi-dev` needed)
- **OS, Process, Environment, Platform & System modules** (`import os|process|environment|platform|system`) with `fork`+`execvp` safe argv execution and timeouts
- **Native Static & Shared Libraries** (`jav build lib.jav --target static-lib|shared-lib`)
- **Parameterized native `async function`s** lowered to cooperative GC-tracked state machines + **native `concurrency` module** (`channel`, `mutex`, `semaphore`)
- **Stabilized native HTTP/1.1 & HTTPS** (OpenSSL 3, **chunked transfer decoding**, relative redirects, SSRF + DNS rebinding + CRLF injection defense)
- **ARC + Bacon-Rajan cycle GC**, **ARC-safe `try`/`catch`**, **GP + SSE2 register allocation**, **DWARF `.debug_line` + CFI frames + `.javdebug.json`**
- **ARM64 Stage B codegen (experimental/code-gen-only on x86-64 host)**
- **Global short CLI with auto-subfolder lookup**: `jav run check`, `jav build app`, `jav test`, `jav check app`, `jav format app`, `jav memory`, `jav packages`, `jav install`, `jav remove`, `jav help`, `jav version`

See [LANGUAGE_SPEC.md](LANGUAGE_SPEC.md), [CHANGELOG.md](CHANGELOG.md), [docs/ffi-guide.md](docs/ffi-guide.md), [docs/os-integration.md](docs/os-integration.md), [docs/native-libraries.md](docs/native-libraries.md), [docs/thread-safety.md](docs/thread-safety.md), and [docs/index.md](docs/index.md).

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
