# JAV Language Specification — v1.0.0 (Stable)

This document is the authoritative specification for **JAV v1.0.0**. It defines guaranteed language semantics shared across the **reference tree-walking interpreter**, the **bytecode compiler & VM (`JBC v2`)**, and the **native Linux x86-64 compiler (`libjav_rt.a`, ABI v5)**, and explicitly distinguishes implementation-specific behavior.

---

## 1. Design Goals & Independence

JAV is a readable, beginner-friendly, general-purpose programming language with its own lexer, parser, AST, bytecode format (`.jbc`), virtual machine, intermediate representation (JAV IR), and native machine-code backend (x86-64 System V AMD64). Python is used only as the current bootstrap host for the compiler and reference engines; **compiled native executables require zero Python runtime (`libpython`)**.

## 2. Lexical Structure

- Encoding: UTF-8 (`.jav`). CRLF and LF line endings are normalized.
- Comments: `# ...` and `// ...` through end of line.
- Identifiers: `[A-Za-z_][A-Za-z0-9_]*`.
- Keywords: `set`, `let`, `to`, `show`, `if`, `else`, `end`, `repeat`, `while`, `for`, `in`, `function`, `with`, `return`, `call`, `stop`, `skip`, `import`, `as`, `try`, `catch`, `fail`, `true`, `false`, `nothing`, `is`, `not`, `and`, `or`, `equals`, `contains`, `test`, `expect`, `await` (and contextual `async` before `function`).
- Literals:
  - Integers (`i64`): `0`, `42`, `-7`.
  - Decimals (`f64`, IEEE-754 double): `3.14`, `0.5`.
  - Strings (`text`, UTF-8): `"..."` or `'...'` with `\n`, `\t`, `\r`, `\\`, `\"`, `\'`, `\0`.
  - Booleans (`bool`): `true`, `false`.
  - Empty value (`none`): `nothing`.

## 3. Types & Value Semantics

| Type | Aliases | Runtime Tag (Native ABI v5) | Notes |
|---|---|---|---|
| `text` | `string` | `JAV_TAG_STR (4)` | UTF-8, ARC-managed; literals immortal in `.rodata` |
| `number` | `int` | `JAV_TAG_I64 (2)` | Signed 64-bit integer (excludes `bool`) |
| `decimal` | `float` | `JAV_TAG_F64 (3)` | IEEE-754 double; shortest round-trip formatting |
| `bool` | `boolean` | `JAV_TAG_BOOL (1)` | Strictly distinct from integers (`true == 1` is `false`) |
| `list` | — | `JAV_TAG_LIST (5)` | Ordered mutable array; ARC + cycle GC |
| `dict` | `dictionary` | `JAV_TAG_DICT (6)` | Insertion-ordered map; immutable scalar keys; ARC + cycle GC |
| `closure` | `function` | `JAV_TAG_CLOSURE (7)` | First-class function + lexical env; ARC + cycle GC |
| `task` | — | `JAV_TAG_TASK (9)` | Cooperative async task handle; ARC + cycle GC |
| `channel` | — | `JAV_TAG_CHANNEL (10)` | Cooperative FIFO channel; ARC + cycle GC |
| `mutex` | — | `JAV_TAG_MUTEX (11)` | Cooperative mutual exclusion lock; ARC + cycle GC |
| `semaphore` | — | `JAV_TAG_SEM (12)` | Cooperative counting semaphore; ARC + cycle GC |
| `none` | `nothing` | `JAV_TAG_NONE (0)` | Absence of value |

- **Truthiness:** `false`, `nothing`, `0`, `0.0`, `""`, `[]`, `{}` are falsy; all other values are truthy.
- **Equality:** `true == 1` and `false == 0` are guaranteed `false` across all three engines.
- **Type Annotations:** Optional (`let x as number = 5`, `function add(a as number, b as number) -> number`). Mismatches raise explicit errors; JAV never silently coerces incompatible types (except widening `i64` -> `f64` when `decimal` is expected).

## 4. Operators & Precedence (Lowest to Highest)

1. `or` (short-circuit boolean)
2. `and` (short-circuit boolean)
3. unary `not`
4. comparisons: `==`, `!=`, `<`, `<=`, `>`, `>=`, `equals`, `contains`, `in`, `not in`, `is [not] [above|below|greater than|less than|equal to|at least|at most|...]`
5. `+`, `-` (`+` adds numbers, concatenates text, or concatenates lists)
6. `*`, `/`, `%` (`/` produces decimal; divide/modulo by zero raises `ZeroDivisionError`)
7. unary `-`
8. `**` (right-associative)
9. calls: `f(a, b)`, `f with a, b`, `call f with a, b`, `await expr`
10. postfix: `(args)`, `[index]`, `.member`
11. primaries: literals, identifiers, `(expr)`, `[...]`, `{...}`

## 5. Scoping & Closure Semantics (Frozen in v1.0.0)

- Control blocks (`if`, `repeat`, `while`, `for`, `try`) share the enclosing function or module scope.
- Every function call creates a fresh local scope linked to its lexical closure environment.
- **Module-level globals are protected from accidental writes:** assigning `set x to ...` inside a function creates/updates a local `x` if `x` exists only at module level (shadowing the global).
- **Enclosing non-global variables are captured mutably:** inside a nested function, assigning `set count to count + 1` updates the enclosing function's `count` binding identically across **Interpreter**, **VM**, and **Native** (`JavCell`).

## 6. Functions, Async/Await & Cooperative Concurrency

- **Synchronous functions:** `function name(params) [-> ret_type] ... end` (and classic `function name with params ... end`).
- **Parameterized async functions:** `async function name(params) [-> ret_type] ... end`.
  - Calling an async function returns a `task` handle and starts executing cooperatively up to its first `await`.
  - `await task` suspends cooperatively until completion/failure/cancellation without blocking the event loop.
  - Inside an `async function`, `await http.get(...)` / `await http.post(...)` execute nonblockingly over POSIX `poll()` + OpenSSL 3.
  - **Guaranteed guarantee:** cooperative single-threaded concurrency (interleaved I/O, timers, channels, mutexes, semaphores). **Not** parallel multi-core OS threading.

## 7. Exceptions & Error Propagation

- `try ... catch [err] ... end` catches language and runtime errors (`RuntimeError`, `ZeroDivisionError`, `IndexError`, `NetworkError`, `SecurityError`, `CancelledError`, etc.) raised locally or by called/awaited functions.
- `fail expr` throws a `RuntimeError`.
- Native execution uses explicit checked exception state (**zero `setjmp`/`longjmp`**) with deterministic ARC scope unwinding.

## 8. Modules & Packages

- `import math`, `import files`, `import json`, `import random`, `import time`, `import text`, `import http`, `import async`, `import concurrency`.
- Local modules: `import "./helper.jav" as helper`. Circular imports and duplicate exports are rejected explicitly.
- Local packages (`jav.toml` / `jav.lock.json`): reproducible SHA-256 lockfiles, zero install-script execution, symlink-escape rejection.

## 9. Memory Ownership Model

- **Interpreter / VM:** logical heap (`memory/`) with iterative mark-and-sweep cycle GC (`jav_gc/`), separate from host Python process RSS.
- **Native Runtime (ABI v5):** explicit ARC ownership (`RETAIN`/`RELEASE` in JAV IR, statically verified before codegen) plus Bacon-Rajan 3-pass trial-deletion cycle GC (`JavList`, `JavDict`, `JavClosure`, `JavCell`, `JavTask`, `JavChannel`, `JavMutex`, `JavSemaphore`). Verified with ASan/LSan (`live=0`).

## 10. CLI Contract (Short & Simple)

- `jav run <file.jav|file.jbc>` (`--engine interpreter|vm|native`)
- `jav build <file.jav>` (standalone native ELF64; `-o`, `-O0|-O1|-O2`, `--debug`, `--arch x86_64|arm64`, `--emit-asm`)
- `jav test [<path>]` (`--engine interpreter|native`, `--verbose`)
- `jav check <file.jav>` | `jav format <path>` | `jav analyze <path>`
- `jav memory` (`--native --stats|--leaks|--gc|--gc-stats|--objects`)
- `jav packages` | `jav install [<pkg>]` | `jav remove <pkg>` | `jav init` | `jav update`
- `jav help [<cmd>]` | `jav version`

## 11. Guaranteed vs. Implementation-Specific

- **Guaranteed:** syntax, types, `true != 1`, lexical closure mutation rules, checked exceptions, SSRF-safe HTTP/HTTPS rules, chunked decoding, cooperative task lifecycle, verifier checks before `.jbc`/native execution.
- **Implementation-specific:** exact heap byte layout, GC collection timing, register allocation choices, `.s` formatting, ARM64 backend (experimental/partial in v1.0.0), host OS/libc versions.
