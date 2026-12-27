# JAV v1.8.0 — Android Native Runtime Parity (Android ABI v4)

## Overview

JAV v1.8.0 removes `jav_android_stubs.c` and compiles **`jav_net.c`**, **`jav_net_v13.c`**, and **`jav_db_ipc.c`** directly into Android `lib/arm64-v8a/libjav_app.so` via Android NDK (`aarch64-linux-android24-clang -shared -fPIC -Wl,--no-undefined`).

- **Android ABI**: `4` (`JAV_ANDROID_ABI_VERSION = 4`)
- **Linux ABI**: `9` (unchanged)
- **Target Architecture**: `arm64-v8a` (`ELF64 DYN AArch64`, Bionic `libc.so`, `libm.so`, `liblog.so`, `libdl.so` — zero glibc)

## Included Directly in `libjav_app.so` (Zero External Deps)

- **Networking (`net`)**: TCP client/server, UDP sockets, IPv4/IPv6, DNS (`getaddrinfo`), timeouts, nonblocking sockets, `EINTR` handling, `epoll`-backed readiness wait, cooperative async networking (`async_connect`, `async_accept`, `async_send`, `async_receive`).
- **HTTP/1.1 (`http`)**: Native HTTP/1.1 client with SSRF protections, redirect revalidation, CRLF injection prevention, chunked encoding, timeouts, and 10 MB body limit.
- **WebSocket (`websocket`)**: RFC 6455 `ws://` client/server framing with built-in pure-C RFC 3174 SHA-1, Base64, and `/dev/urandom` entropy when `JAV_HAS_OPENSSL=0`.
- **IPC (`ipc`)**: Unix domain sockets, POSIX pipes, and Android shared memory (`ASharedMemory_create` via `dlopen("libandroid.so")` on API 26+, bounded file-backed `mmap` fallback on API 24–25).
- **Atomics & Threads (`atomic`, `thread`)**: C11 atomic operations and pthreads.
- **UI & Lifecycle (`android`, `android_ui`)**: All v1.7.0 native Views, generation-tagged handles, closure callbacks, and multi-module compilation preserved.

## Optional External Cross-Built Dependencies (NOT Pre-Bundled)

No cross-compiled OpenSSL 3 or SQLite3 `.so` artifacts exist in this repository. `android/builder.py` provides explicit opt-in hooks:

- **`JAV_ANDROID_OPENSSL_DIR`**: Directory containing `include/openssl/ssl.h`, `lib/libssl.so`, and `lib/libcrypto.so` for `arm64-v8a`. When set, compiles with `-DJAV_HAS_OPENSSL=1` and bundles `libssl.so` + `libcrypto.so` into the APK. When unset, calling `net.tls_connect` or `https://` raises `TLSError` honestly (never disables verification, never fakes success).
- **`JAV_ANDROID_SQLITE_DIR`**: Directory containing `lib/libsqlite3.so` (or `libsqlite3.so`) for `arm64-v8a`. When set, bundles `libsqlite3.so` into the APK and `jav_db_ipc.c` loads it via `dlopen("libsqlite3.so")`. When unset, calling `sqlite.open` raises `DatabaseError`.

## Verification Scope (Honest Status)

- **Host ASan (`tests/test_v18_android_parity.py`)**: Compiled with `-DJAV_HAS_OPENSSL=0` + AddressSanitizer; verified TCP loopback, POSIX pipe round-trip, and `TLSError` on `net.tls_connect`.
- **NDK Cross-Compilation & ELF Inspection**: Verified real `arm64-v8a` `libjav_app.so` (127,452-byte signed APK) with `llvm-readelf` (`ELF64 DYN AArch64`, `NEEDED: libm.so, liblog.so, libdl.so, libc.so`).
- **Physical Device / Emulator**: **Not run in v1.8.0** — `adb devices` reported zero connected devices/emulators during this build.
