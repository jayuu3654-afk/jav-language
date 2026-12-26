# JAV Long-Term Architecture

JAV is designed so its current Python implementation is a **temporary bootstrap host**, never a permanent dependency.

## Layered Architecture (v0.4.0)

```text
Source (.jav)
   │
   ▼
[Frontend: compiler/tokens.py, lexer.py, ast_nodes.py, parser.py]
   │  (produces runtime-independent AST)
   ├──► [Tooling: formatter/, analyzer/, typechecker/, packages/, testing/]
   │
   ├──► [Reference Engine: compiler/interpreter.py]
   │
   └──► [Bytecode Compiler: bytecode/compiler.py]
            │
            ▼
        [CodeObject + Verifier + Serializer (.jbc) + Disassembler]
            │
            ▼
        [Stack VM: vm/virtual_machine.py]
            │
            ▼
        [Host Bridge: vm/runtime_bridge.py] ──► [standard_library/]
```

## Portability Roadmap

1. **v0.1.0–v0.3.0 (Complete):** Custom frontend, reference tree-walking interpreter, stdlib (`math`, `text`, `random`, `time`, `files`, `json`, `http`), formatter, static analyzer, optional type system, local package manager, native test runner, and docs.
2. **v0.4.0 (Current):** Independent stack-based bytecode ISA (`JBC v1`), AST-to-bytecode compiler, verifier, safe `.jbc` binary serializer with SHA-256 integrity checks, disassembler, separate VM, differential testing, and benchmarks.
3. **v0.5.0 (Planned):** Constant folding, peephole optimizations, upvalue cells for mutable closure state (optional spec update), richer stack traces, and LSP/editor tooling.
4. **v1.0.0+ (Future):** Reimplement the VM and runtime in a systems language (C/Rust/Zig) executing the **exact same `.jbc` bytecode format**, eliminating the Python runtime dependency completely.
5. **Self-hosting (Long-Term):** Rewrite the JAV lexer, parser, and bytecode compiler in JAV itself compiling to `.jbc`.
6. **Native Codegen (Long-Term):** Add an AOT backend (LLVM / C / Cranelift) consuming JAV bytecode or IR before building higher-level ecosystems (Web, Mobile, AI/ML, Desktop, Games).

## Separation Principles

- No stage generates Python source code or invokes `eval()` / `exec()`.
- `.jbc` files contain **only** structured opcodes, constants, and source metadata — never pickled Python objects.
- Verification (`bytecode/verifier.py`) runs before **every** VM execution of serialized bytecode.
- The reference interpreter remains available for differential testing whenever compiler or VM changes are made.
