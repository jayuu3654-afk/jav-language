# JAV v1.1.0 Native Libraries (`static-lib` & `shared-lib`)

JAV v1.1.0 compiles JAV modules into genuine ELF64 static (`.a`) and shared (`.so`) native libraries with ABI v6 metadata:

```bash
jav build mathlib.jav --target static-lib -o libmathlib.a
jav build mathlib.jav --target shared-lib -o libmathlib.so
```

## Exported Symbols & ABI

- Each top-level function `foo` is exported as `jav_fn_foo`.
- Every library exports `int64_t jav_lib_abi_version(void)` returning **`6`**.
- `main()` is omitted on library builds so libraries link cleanly into C hosts or load via `dlopen()` / JAV `ffi`.
- Shared libraries compile both user code and `libjav_rt_pic.a` with `-fPIC` and link `-lm -lssl -lcrypto -ldl`.
- Reproducible metadata is written to `<output>.javbuild.json` (`target_kind`, `abi_version`, `exported_symbols`, `globals`, `modules`).
