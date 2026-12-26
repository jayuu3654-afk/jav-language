# Native Exception Handling (`try` / `catch`)

JAV v0.8.0 implements native `try` / `catch` using **explicit checked exception state** — with **zero `setjmp`/`longjmp`** — so every exited scope executes its deterministic ARC `RELEASE` calls.

## Runtime State (`jav_rt.h` ABI v3)

```c
void    jav_rt_try_push(void);
void    jav_rt_try_pop(void);
int64_t jav_rt_exc_has(void);
JavStr *jav_rt_exc_message(void);
JavStr *jav_rt_exc_type(void);
void    jav_rt_exc_clear(void);
void    jav_rt_exc_set(const char *exc_type, const char *msg, const char *filename, int64_t line);
void    jav_rt_exc_rethrow(void);
```

## How Unwinding Works

1. Entering a `try` block emits `TRY_PUSH` (`g_try_depth++`).
2. When `g_try_depth > 0`, runtime panics (`fail`, division/modulo by zero, out-of-range index, missing dictionary key, negative `math.sqrt`, sandbox escape, malformed JSON, circular JSON stringify) record the typed exception and **return safely** instead of calling `exit(1)`.
3. After potentially throwing IR ops (`DIV_*`, `MOD_*`, `POW_I64`, `LIST_GET`, `DICT_GET`, `CALL`, `CALL_CLOSURE`, `STDLIB_CALL`, `EXC_THROW`), the compiler emits `CHECK_EXC <target>`:
   - Inside a `try` block: jumps to `try_unwind`, which emits `TRY_POP` and enters `catch`, binding the error message via `EXC_TAKE` (which also clears exception state).
   - Inside a called function: jumps to the function's shared `exc_exit` block, which runs **all normal ARC `RELEASE` calls** for owned locals before returning to the caller.
4. When `g_try_depth == 0`, uncaught errors print the standard formatted JAV message to `stderr` and exit with status `1`.

## Verified Cases (ASan/LSan)

- Division by zero, list index out of range, missing dictionary key.
- Deep multi-frame unwinding (`boom_deep(3)` → caller `try/catch`).
- Nested `try`/`catch` blocks.
- Errors raised by `math.sqrt(-4)`, `files.read("../outside.txt")`, and `json.parse("{bad json")`.
- Zero leaks and zero double-frees under AddressSanitizer + LeakSanitizer.
