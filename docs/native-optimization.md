# JAV Native Optimization Pipeline (`native/ir/optimizer.py`)

Optimization levels selectable via `-O0`, `-O1` (default), or `-O2`:

| Level | Passes |
|---|---|
| `-O0` | No optimization passes; preserves 1:1 lowered IR for debugging (`--debug` adds source-line asm comments and `-g` debug symbols). |
| `-O1` | Local constant propagation, constant folding (skips division/modulo by zero, negative zero-pow, overflow), copy propagation, constant conditional branch folding (`if true` / `if false`), and unreachable basic block elimination. |
| `-O2` | Everything in `-O1` plus local Common Subexpression Elimination (CSE) within basic blocks and dead pure `CONST`/`COPY` slot removal. |

Every optimization preserves JAV's observable semantics, side effects, and runtime exceptions. The IR verifier (`native/ir/verifier.py`) runs **both before and after** optimization.
