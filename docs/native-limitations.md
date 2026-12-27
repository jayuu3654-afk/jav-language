# JAV Native Compiler Limitations (`v1.0.0`)

## Feature Status Matrix

| Feature | Status | Notes |
|---|---|---|
| x86-64 Linux ELF64 backend | **Stable (primary target)** | Default host target |
| ARC + Bacon-Rajan cycle GC | **Stable** | Tracks lists, dicts, closures, cells, tasks, channels, mutexes, semaphores (`live=0`) |
| Native `try`/`catch` (no `setjmp`) | **Stable** | Deterministic ARC unwinding |
| Native closures + mutable `JavCell` | **Stable** | Matches Interpreter & VM (`11 12 13`) |
| Parameterized `async function` | **Stable** | Cooperative state machines (`JavClosure` + `JavCell` frame); nonblocking `await http.get` |
| Cooperative `concurrency` module | **Stable** | Single-threaded FIFO `channel`, `mutex`, `semaphore` (**not** OS-thread locks) |
| `math`, `files`, `json`, `random`, `time`, UTF-8 `text` | **Stable** | Pure C11, zero Python |
| `http` / HTTPS + chunked + relative redirects + SSRF | **Stable** | OpenSSL 3 `SSL_VERIFY_PEER`, DNS rebinding mitigation, TLS rejection verified |
| Native `expect` + `jav test --engine native` | **Stable** | Isolated subprocess per test |
| DWARF `.debug_line` + CFI unwind frames (`--debug`) | **Stable** | Verified with `readelf` (no full var-location DWARF expressions yet) |
| ARM64 Linux backend (`--arch arm64`) | **Experimental / Partial** | Stage A AAPCS64 `.s` + `x19`–`x28` regalloc; no cross-assembler installed on host |
| Windows / macOS native targets | **Unsupported** | Interpreter/VM run via Python 3.12+ |
| HTTP/2 & cookies | **Planned / Out of v1.0** | HTTP/1.1 with `Connection: close` |
| Native parallel OS multithreading | **Planned / Out of v1.0** | Cooperative single-threaded async only |

## Honest Toolchain Notes

- `aarch64-linux-gnu-as`, `aarch64-linux-gnu-gcc`, and `qemu-aarch64` are not installed on this host.
- `gdb` and `valgrind` are not installed on this host; memory safety was verified with GCC AddressSanitizer + LeakSanitizer (`-fsanitize=address`).
- `random.randint`/`random()` use Xoshiro256** (non-cryptographic); use `random.secure_int` (`/dev/urandom`) for security-sensitive randomness.
