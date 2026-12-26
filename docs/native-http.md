# Native HTTP/HTTPS & Async Networking (`jav_net.c`)

Implemented in standard C11 using POSIX nonblocking sockets, `poll()`, and **OpenSSL 3** (`-lssl -lcrypto`). Zero Python dependencies at runtime.

## API (`import http`)

- `http.get(url[, headers[, timeout]]) -> dict`
- `http.post(url, body[, headers[, timeout]]) -> dict`
- `http.post_json(url, value[, headers[, timeout]]) -> dict`
- `http.get_async(url[, headers[, timeout]]) -> task`
- `http.post_async(url, body[, headers[, timeout]]) -> task`

Response dictionary keys (automatically typed in native code): `{status: number, ok: bool, body: text, headers: dict, url: text}`.

## Security Controls

- **Allowed schemes:** `http://` and `https://` only.
- **CRLF / control injection:** rejects `\r`, `\n`, `\0` in URLs, header names, and header values (`SecurityError`).
- **SSRF defense (default ON):** resolves host via `getaddrinfo()`, blocks loopback (`127.0.0.0/8`, `::1`), private (`10/8`, `172.16/12`, `192.168/16`, `fc00::/7`), link-local (`169.254/16`, `fe80::/10`), CGNAT (`100.64/10`), unspecified, multicast, and IPv4-mapped IPv6 (`::ffff:127.0.0.1`).
- **DNS rebinding mitigation:** connects directly to the validated `sockaddr` returned by `getaddrinfo()` instead of re-resolving on connect.
- **Redirects:** maximum 5 redirects, with full URL and IP revalidation after every redirect.
- **Bounds:** configurable timeout (default 10s, max 120s) and 10 MB response body cap.
- **TLS verification:** `SSL_VERIFY_PEER`, system CA store, SNI, and hostname verification (`SSL_set1_host`).
- **Local testing opt-in:** set `JAV_HTTP_ALLOW_LOCALHOST=1` explicitly (disabled by default).

## Limitations

- Does not yet implement HTTP/2, chunked transfer decoding, or cookie jars.
- Async HTTP uses single-threaded cooperative `poll()` concurrency (not multi-threaded OS parallelism).
