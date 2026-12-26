# Native Closures & Nested Functions

JAV v0.8.0 compiles nested functions into heap-allocated, ARC- and GC-tracked native closures (`JavClosure`).

## Runtime Representation (`jav_rt.h` ABI v3)

```c
typedef struct JavCell {
    JavGCHeader gc;   /* tracked by trial-deletion cycle GC */
    JavBox value;
} JavCell;

typedef struct JavClosure {
    JavGCHeader gc;   /* tracked by trial-deletion cycle GC */
    void *fn_ptr;     /* offset 48: native machine-code pointer */
    int64_t env_len;
    JavBox *env;      /* captured JavCell* boxes */
} JavClosure;
```

## Compilation & Calling Convention

1. `ASTLowerer._find_free_vars` discovers variables referenced from enclosing scopes.
2. Each captured variable is promoted to a shared `JavCell` (`CELL_NEW`) so outer and inner (and sibling) closures read and update the same state (`CELL_GET` / `CELL_SET`).
3. The closure body is compiled as a standalone IR function (`__closure_<n>`) whose hidden first argument (`%rdi`) is the `JavClosure*` pointer. User arguments shift to `%rsi`..`%r9`.
4. `CALL_CLOSURE` loads `fn_ptr` from offset `48(%rdi)` and executes `call *%r11`.
5. Closures returned from functions are retained (`+1`) via ARC, so calling them after the outer function returns is safe and leak-free.
6. Cyclic closure/cell graphs are reclaimed by the trial-deletion cycle GC.

## Note on Mutable Capture Semantics

The existing Python interpreter and VM treat `set x to ...` inside nested functions as local shadowing (`global_x` tests depend on this). Native top-level functions remain isolated from `__jav_main` globals, while native nested closures use shared `JavCell` boxes so stateful closures like `make_counter` and sibling `push_val`/`peek_val` share updates cleanly.
