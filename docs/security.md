# JAV v1.0.0 Security Model & Limitations

## Implemented Security Controls

1. **Zero Arbitrary Code Execution:** No Python `eval()`, `exec()`, or `pickle` anywhere in the compiler, VM, bytecode serializer, or native runtime.
2. **Verified Bytecode (`.jbc`):** Magic header (`JAVB`), version check, payload length, SHA-256 digest, and static stack/opcode verification before execution.
3. **File I/O Sandboxing (`files`, `json`):** Application-level canonical path checks (`realpath()` / `resolve()`) blocking `..` traversal and symlink escapes outside the workspace/`JAV_SANDBOX_ROOT`. (Not OS-level container/seccomp isolation.)
4. **Native HTTP/HTTPS (`jav_net.c`):**
   - Only `http://` and `https://` schemes allowed.
   - CRLF / NUL control injection rejected in URLs, request headers, and redirect `Location` headers.
   - Default SSRF blocklist: loopback (`127.0.0.0/8`, `::1`), private RFC1918 (`10/8`, `172.16/12`, `192.168/16`), link-local (`169.254/16`, `fe80::/10`), CGNAT (`100.64/10`), unspecified, multicast, unique-local IPv6 (`fc00::/7`), and IPv4-mapped IPv6 (`::ffff:a.b.c.d`).
   - Direct connect to validated `sockaddr` returned by `getaddrinfo()` (DNS rebinding mitigation).
   - Redirect cap (5 hops), relative redirect resolution, and full SSRF IP revalidation on every hop.
   - TLS verification via OpenSSL 3 (`SSL_VERIFY_PEER`, system CA store, SNI, `SSL_set1_host`). Verified against untrusted self-signed cert.
   - Timeouts (default 10s, max 120s) and 10 MB response body limit (enforced during both raw read and chunked decoding).
   - Local testing requires explicit `JAV_HTTP_ALLOW_LOCALHOST=1`.
5. **Package Integrity (`packages/manager.py`):**
   - Never executes package installation scripts.
   - Strict schema validation for `jav.toml` and `jav.lock.json` (corrupted lockfiles rejected cleanly with `JavPackageError`).
   - Rejects entry paths and symlinks escaping the package directory.
   - Deterministic SHA-256 digests recorded in `jav.lock.json`.
6. **Memory Safety (Native Runtime):**
   - Ownership verification + ARC + Bacon-Rajan cycle GC.
   - Null-safe retain/release with use-after-free and double-free traps.
   - Verified with GCC AddressSanitizer + LeakSanitizer (`live=0`).

## Honest Known Limitations

- Application-level file sandboxing is not a replacement for OS containers/seccomp/AppArmor.
- `random.randint`/`random()` use Xoshiro256** (non-cryptographic); use `random.secure_int` (`/dev/urandom`) for security-sensitive randomness.
- HTTP/2 and cookie jars are not implemented.
- Python-hosted `standard_library/http_mod.py` does not replicate every native SSRF/IP blocklist rule.
- No software system can guarantee perfect security; report vulnerabilities and run untrusted code inside OS isolation.
