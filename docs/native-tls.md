# JAV v1.3.0 Native TLS (`OpenSSL 3`)

Built directly on the existing **OpenSSL 3** dependency (`-lssl -lcrypto`). No custom cryptography is implemented.

## Security Defaults (Never Disabled by Default)

- `SSL_VERIFY_PEER` enforced with system CA store (`SSL_CTX_set_default_verify_paths`).
- Optional explicit custom CA bundle via `net.tls_connect(host, port[, ca_file[, timeout_sec]])`.
- TLS SNI (`SSL_set_tlsext_host_name`) and hostname verification (`SSL_set1_host`).
- Nonblocking handshake with configurable timeout via `poll()`/`epoll`.
- Safe `SSL_shutdown()` and `SSL_CTX_free()` on close or failure.
- Certificate errors never leak private keys or connection secrets.
