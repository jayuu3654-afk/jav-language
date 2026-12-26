# JAV Native ABI (`v0.6.0`, x86-64 System V AMD64)

## Calling Convention

- Generated functions use symbol prefix `jav_fn_<name>`.
- Entry point: C `main(void)` calls `jav_rt_init()`, `jav_fn___jav_main()`, `jav_rt_shutdown()`, and returns exit code in `%rax`.
- Integer/pointer arguments 1–6: `%rdi`, `%rsi`, `%rdx`, `%rcx`, `%r8`, `%r9`.
- Additional arguments (7+): pushed right-to-left on stack with 16-byte stack alignment before `call`.
- Floating-point runtime math helpers (`jav_rt_mod_f64`, `jav_rt_pow_f64`, `jav_rt_abs_f64`) pass `double` arguments in `%xmm0`, `%xmm1` and return in `%xmm0`.
- Stack frames align `%rsp` to 16 bytes before every `call` instruction.

## Value Tags (`jav_rt.h`)

| Constant | Value | IR Type | Slot Representation |
|---|---|---|---|
| `JAV_TAG_NONE` | `0` | `none` | `0` |
| `JAV_TAG_BOOL` | `1` | `bool` | `0` or `1` |
| `JAV_TAG_I64` | `2` | `i64` | signed 64-bit integer |
| `JAV_TAG_F64` | `3` | `f64` | IEEE-754 double bit pattern |
| `JAV_TAG_STR` | `4` | `str` | `JavStr*` pointer |
| `JAV_TAG_LIST` | `5` | `list` | `JavList*` pointer |

## Struct Layouts

```c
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
```
