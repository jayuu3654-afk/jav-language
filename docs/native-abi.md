# JAV Native ABI (`v0.8.0`, ABI v3, x86-64 System V AMD64)

`JAV_RT_ABI_VERSION` is **`3`** (queried via `jav_rt_abi_version()`). ABI v2 binaries are not compatible with ABI v3 archives because `JavList` and `JavDict` embed `JavGCHeader`.

## Calling Convention

- Entry-module functions: `jav_fn_<name>`. Imported modules: `jav_fn_mod_<module>__<name>`.
- Closure functions: hidden arg0 (`%rdi`) is `JavClosure*`; user args shift to `%rsi`..`%r9`. `fn_ptr` is at offset **`48`** inside `JavClosure`.
- Entry point: C `main(void)` calls `jav_rt_init()`, `jav_fn___jav_main()`, `jav_rt_shutdown()`, returning exit code in `%rax`.
- GP callee-saved allocator pool: `%rbx`, `%r12`–`%r15`.
- SSE2 caller-saved allocator pool (non-call-crossing `f64` only): `%xmm8`–`%xmm15`.
- Stack frames align `%rsp` to 16 bytes before every `call`.

## Value Tags (`jav_rt.h`)

| Constant | Value | IR Type | Representation |
|---|---|---|---|
| `JAV_TAG_NONE` | `0` | `none` | `0` |
| `JAV_TAG_BOOL` | `1` | `bool` | `0` or `1` |
| `JAV_TAG_I64` | `2` | `i64` | signed 64-bit integer |
| `JAV_TAG_F64` | `3` | `f64` | IEEE-754 double |
| `JAV_TAG_STR` | `4` | `str` | `JavStr*` (ARC) |
| `JAV_TAG_LIST` | `5` | `list` | `JavList*` (ARC + GC) |
| `JAV_TAG_DICT` | `6` | `dict` | `JavDict*` (ARC + GC) |
| `JAV_TAG_CLOSURE` | `7` | `closure` | `JavClosure*` (ARC + GC) |
| `JAV_TAG_CELL` | `8` | `cell` | `JavCell*` (ARC + GC) |

## GC Header (`sizeof(JavGCHeader) == 48`)

```c
typedef struct JavGCHeader {
    int64_t refcount;            // offset 0
    int64_t gc_refs;             // offset 8
    int64_t gc_kind;             // offset 16
    int64_t gc_state;            // offset 24 (0=normal, 1=live, 2=dying)
    struct JavGCHeader *gc_prev; // offset 32
    struct JavGCHeader *gc_next; // offset 40
} JavGCHeader;
```
