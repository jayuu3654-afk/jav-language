# JAV Native Compiler Limitations (`v0.9.0`)

## Feature Status Matrix

| Feature | Status | Notes |
|---|---|---|
| x86-64 Linux ELF64 backend | **Fully implemented** | Default host target |
| ARC + Bacon-Rajan cycle GC | **Fully implemented** | ASan/LSan verified (`live=0`) |
| Native `try`/`catch` (no `setjmp`) | **Fully implemented** | Deterministic ARC unwinding |
| Native closures + `JavCell` | **Fully implemented** | Mutable shared captures |
| `math`, `files`, `json`, `random`, `time`, `text` | **Fully implemented** | Pure C11, zero Python |
| `http` / HTTPS + SSRF + async HTTP | **Fully implemented** | POSIX + OpenSSL 3 + `poll()` |
| Cooperative async/await (`JavTask`) | **Fully implemented** | Single-threaded (not parallel OS threads) |
| Typed JSON literal inference | **Fully implemented** | Explicit annotations win; non-literal JSON still needs annotation |
| Native `expect` + `jav test --engine native` | **Fully implemented** | Isolated subprocess per test |
| DWARF `.debug_line` info (`--debug`) | **Fully implemented** | Verified with `readelf` (no full var-location DWARF yet) |
| ARM64 Linux backend (`--arch arm64`) | **Partially implemented** | Valid AAPCS64 `.s` + `x19`–`x28` regalloc; no cross-assembler installed on host |
| `concurrency` (channels/mutexes) | **Unsupported** | Explicit `JavNativeCompileError` |
| Parameterized `async function` syntax | **Unsupported** | Use `http.get_async`, `http.post_async`, `async.sleep` |
| HTTP/2, chunked encoding, cookies | **Planned** | HTTP/1.1 with `Connection: close` |
| Native parallel OS threads | **Planned** | Cooperative async only today |

## Honest Toolchain Notes

- `aarch64-linux-gnu-as`, `aarch64-linux-gnu-gcc`, and `qemu-aarch64` are not installed on this host.
- `gdb` and `valgrind` are not installed on this host; memory safety was verified with GCC AddressSanitizer + LeakSanitizer (`-fsanitize=address`).
- `random.randint`/`random()` use Xoshiro256** (non-cryptographic); use `random.secure_int` (`/dev/urandom`) for security-sensitive randomness.
