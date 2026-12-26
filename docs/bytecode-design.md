# JAV Bytecode Design (`JBC v1`)

The JAV Bytecode format (`JBC`) is a portable, stack-based instruction set decoupled from Python internals.

## 1. Execution Model

- **Operand Stack:** LIFO stack holding runtime values during expression evaluation.
- **Call Frames:** Each module or function invocation gets a `Frame` containing its `CodeObject`, instruction pointer (`ip`), lexical `Scope`, and exception handler stack.
- **Lexical Closures:** `MAKE_FUNCTION` pairs a nested `CodeObject` with the defining frame's `Scope`.
- **Exception Handling:** `SETUP_TRY handler_ip` pushes `(handler_ip, stack_depth)` onto the active frame's handler stack. When a `JavError` occurs, the VM unwinds frames until it finds a handler, restores the stack depth, pushes `err.message`, and jumps to `handler_ip`.

## 2. `.jbc` Binary File Format

| Offset | Size | Field | Description |
|---|---|---|---|
| `0` | 4 bytes | Magic | ASCII `JAVB` (`0x4A 0x41 0x56 0x42`) |
| `4` | 2 bytes | Format Version | Unsigned big-endian `uint16` (writes `2`; loader accepts both `1` and `2`) |
| `6` | 4 bytes | Flags | Reserved `uint32` (`0`) |
| `10` | 32 bytes | SHA-256 Digest | Integrity checksum over the raw payload bytes |
| `42` | 4 bytes | Payload Length | Unsigned big-endian `uint32` |
| `46` | N bytes | Payload | UTF-8 JSON containing `format`, `format_version`, `language_version`, and recursive `code` object |

No Python `pickle` or dynamic code execution is ever used. Every loaded `.jbc` file is verified for magic, version, length, SHA-256 checksum, schema validity, and bytecode safety before execution.

## 3. Instruction Set Summary

| Group | Opcodes |
|---|---|
| Stack & Constants | `NOP`, `LOAD_CONST`, `POP_TOP`, `DUP_TOP`, `TO_BOOL` |
| Variables & Types | `LOAD_NAME`, `STORE_NAME`, `DEFINE_TYPED`, `LOAD_FAST`, `STORE_FAST` |
| Arithmetic & Unary | `BINARY_ADD`, `BINARY_SUB`, `BINARY_MUL`, `BINARY_DIV`, `BINARY_MOD`, `BINARY_POW`, `UNARY_NEG`, `UNARY_NOT` |
| Comparisons | `COMPARE_EQ`, `COMPARE_NEQ`, `COMPARE_LT`, `COMPARE_LTE`, `COMPARE_GT`, `COMPARE_GTE`, `CONTAINS`, `IN_CONTAINER`, `NOT_IN_CONTAINER` |
| Control Flow | `JUMP`, `POP_JUMP_IF_FALSE`, `POP_JUMP_IF_TRUE` |
| Collections & Fields | `BUILD_LIST`, `BUILD_DICT`, `GET_INDEX`, `SET_INDEX`, `GET_ATTR`, `SET_ATTR` |
| Functions | `MAKE_FUNCTION`, `CALL_FUNCTION`, `CALL_IF_ZERO_ARG`, `RETURN_VALUE`, `MAKE_ASYNC_FUNCTION`, `AWAIT_VALUE` |
| Iteration | `MAKE_ITER`, `FOR_ITER`, `CHECK_REPEAT_COUNT` |
| Runtime & Tooling | `SHOW`, `SETUP_TRY`, `POP_TRY`, `RAISE_ERROR`, `IMPORT_MODULE`, `EXPECT_ASSERT`, `HALT` |

Every instruction stores `(opcode, operand, line, column)` so runtime errors and disassembler output map directly back to JAV source locations.

## 4. Bytecode Verifier Checks

Before executing any `CodeObject`, `bytecode/verifier.py` verifies:
1. Every opcode is a valid `OpCode`.
2. Every operand matches its opcode's required type and range (e.g. non-negative counts, valid constant index).
3. Every jump target (`JUMP`, `POP_JUMP_IF_*`, `FOR_ITER`, `SETUP_TRY`) is within `[0, len(instructions) - 1]`.
4. Nested function `CodeObject` entries in the constant table have valid parameter lists and return metadata.
5. Abstract stack-depth simulation detects guaranteed stack underflow on linear/reachable paths.
6. `POP_TRY` / `SETUP_TRY` balance warnings are caught when malformed.
