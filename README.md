<p align="center">
  <img src="assets/jav-logo.svg" alt="JAV Programming Language Logo" width="128" height="128">
</p>

# JAV Programming Language

**JAV** is a simple, readable, beginner-friendly general-purpose programming language built from scratch in Python (no `eval()` or `exec()`, zero runtime dependencies).

Current version: **`v0.9.0`** — includes the reference **tree-walking interpreter**, **bytecode compiler & optimized VM (`JBC v2`, v1-compatible)**, **x86-64 native compiler & runtime (`libjav_rt.a`, ABI v4)** with **ARC + trial-deletion cycle GC**, **ARC-safe `try`/`catch`**, **native closures**, **C11 stdlib (`math`, `files`, `json`, `random`, `time`, UTF-8 `text`, OpenSSL 3 SSRF-safe `http`)**, **cooperative `poll()` async/await + async HTTP**, **native `expect` & `jav test --engine native`**, **DWARF `.debug_line`**, **typed JSON inference**, **GP + SSE2 register allocation**, and a **partial ARM64 AAPCS64 assembly backend** (`--arch arm64 --emit-asm`).

See [CHANGELOG.md](CHANGELOG.md), [JAV_LANGUAGE_SPECIFICATION.md](JAV_LANGUAGE_SPECIFICATION.md), [JAV_LONG_TERM_ARCHITECTURE.md](JAV_LONG_TERM_ARCHITECTURE.md), and [docs/index.md](docs/index.md).

## Quick Start

```bash
# Run with default interpreter, optimized VM, or native x86-64 executable
python3 jav.py run examples/hello.jav
python3 jav.py run examples/hello.jav --engine vm --optimize
python3 jav.py run examples/hello.jav --engine native -O2

# Compile a standalone ELF64 native executable (zero Python runtime required!)
python3 jav.py targets
python3 jav.py inspect-ir examples/hello.jav -O2
python3 jav.py compile examples/hello.jav --target native -O2 --output hello_bin
python3 jav.py inspect-native hello_bin
./hello_bin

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
- `http` allows only `http://`/`https://`, blocks CRLF headers, enforces timeouts (default 10s, max 120s) and a 10 MB response cap, with no SSRF IP blocklist.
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
