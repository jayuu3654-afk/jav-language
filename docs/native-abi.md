# JAV Native ABI (`v0.7.0`, ABI v2, x86-64 System V AMD64)

`JAV_RT_ABI_VERSION` is **`2`** (queried via `jav_rt_abi_version()`).

## Calling Convention

- Entry-module functions use symbol prefix `jav_fn_<name>`.
- Imported-module functions use deterministic mangling: `jav_fn_mod_<module>__<name>`.
- Entry point: C `main(void)` calls `jav_rt_init()`, `jav_fn___jav_main()`, `jav_rt_shutdown()`, and returns exit code in `%rax`.
- Integer/pointer arguments 1–6: `%rdi`, `%rsi`, `%rdx`, `%rcx`, `%r8`, `%r9`.
- Additional arguments (7+, e.g. `jav_rt_dict_set`): pushed right-to-left on stack with 16-byte stack alignment before `call` and cleaned up with `addq $cleanup, %rsp` after `call`.
- Callee-saved GP register pool allocated by linear scan: `%rbx`, `%r12`, `%r13`, `%r14`, `%r15`.
- Floating-point runtime math helpers (`jav_rt_mod_f64`, `jav_rt_pow_f64`, `jav_rt_abs_f64`) pass `double` arguments in `%xmm0`, `%xmm1` and return in `%xmm0`.
- Stack frames align `%rsp` to 16 bytes before every `call` instruction.

## Value Tags (`jav_rt.h`)

| Constant | Value | IR Type | Slot Representation |
|---|---|---|---|
| `JAV_TAG_NONE` | `0` | `none` | `0` |
| `JAV_TAG_BOOL` | `1` | `bool` | `0` or `1` |
| `JAV_TAG_I64` | `2` | `i64` | signed 64-bit integer |
| `JAV_TAG_F64` | `3` | `f64` | IEEE-754 double bit pattern |
| `JAV_TAG_STR` | `4` | `str` | `JavStr*` pointer (ARC) |
| `JAV_TAG_LIST` | `5` | `list` | `JavList*` pointer (ARC) |
| `JAV_TAG_DICT` | `6` | `dict` | `JavDict*` pointer (ARC) |

## Struct Layouts

```c
typedef uint64_t JavHash;

typedef struct JavStr {
    int64_t refcount;   // offset 0
    int64_t length;     // offset 8
    char *data;         // offset 16
} JavStr;

typedef struct JavBox {
    int64_t tag;        // offset 0
    int64_t bits;       // offset 8
} JavBox;

typedef struct JavList {
    int64_t refcount;   // offset 0
    int64_t length;     // offset 8
    int64_t capacity;   // offset 16
    JavBox *items;      // offset 24
} JavList;

typedef struct JavDictEntry {
    int64_t state;      // 0=EMPTY, 1=OCCUPIED, 2=TOMBSTONE
    JavHash hash;
    JavBox key;
    JavBox value;
    int64_t prev;       // insertion-order link
    int64_t next;       // insertion-order link
} JavDictEntry;

typedef struct JavDict {
    int64_t refcount;
    int64_t length;
    int64_t tombstones;
    int64_t capacity;
    int64_t head;
    int64_t tail;
    JavDictEntry *entries;
} JavDict;
```

## ARC ABI Rules

- `jav_rt_retain_val(bits, tag)` and `jav_rt_release_val(bits, tag)` safely ignore `bits == 0` and `JAV_IMMORTAL_REF`.
- Functions **borrow** managed parameters (caller retains ownership across the call) and return **+1 owned** managed values.
- Callees release all owned managed local slots before `ret`.
