# JAV v1.1.0 C FFI & Controlled Native Pointers (`import ffi`)

JAV v1.1.0 implements a **real, zero-`libffi-dev` System V AMD64 C FFI** (`dlopen`/`dlsym`/`dlclose`) in `native/runtime/src/jav_sys.c` (and a matching `ctypes`-backed implementation for the Interpreter/VM).

## Loading & Calling C Functions

```jav
import ffi

set lm to ffi.load("libm.so.6")
set sqrt_fn to ffi.function(lm, "sqrt", "f64", ["f64"])
let result as decimal = ffi.call(sqrt_fn, [25.0])
show result   # 5
show ffi.close(lm)
```

Supported signature type names: `"void"`, `"i64"`, `"i32"`, `"bool"`, `"f64"`, `"cstr"`, `"ptr"`. Up to **6 validated arguments** are supported.

- Missing symbols raise `RuntimeError`.
- Wrong argument count or mismatched argument types raise `TypeError` **before** calling C.
- Every `JavFfiFn` retains its parent `JavFfiLib`, preventing unloading while a function handle is live.

## Controlled Native Pointers

- `ffi.alloc(bytes)` -> owned `JavPtr` (`1 byte .. 64 MB`, zero-initialized)
- `ffi.free(ptr)` -> frees owned pointers only (rejects `null`, double-free, and borrowed/external foreign pointers!)
- `ffi.null_ptr()`, `ffi.is_null(ptr)`, `ffi.ptr_size(ptr)`, `ffi.ptr_ownership(ptr)`
- Bounds-checked memory access: `ffi.read_i64(ptr, off)`, `ffi.write_i64(ptr, off, val)`, `ffi.read_f64(ptr, off)`, `ffi.write_f64(ptr, off, val)`, `ffi.write_text(ptr, str)`, `ffi.read_text(ptr[, max_len])`

> **Security honesty:** Native C code invoked via `ffi` runs with full process privileges outside JAV's memory-safety guarantees. Never load untrusted `.so` files or pass wrong declared C signatures.
