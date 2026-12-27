# Native Networking (`import net`) — JAV v1.3.0 (ABI v8)

JAV's native networking module uses POSIX sockets (`AF_INET`, `AF_INET6`), `getaddrinfo()` DNS resolution, `EINTR` retry loops, partial send/recv handling, OpenSSL 3 TLS, and **Linux `epoll`** readiness waits. Zero Python code runs inside compiled native executables.

## TCP & UDP API

```jav
import net

set srv to net.tcp_server("127.0.0.1", 0)
set port to srv.local_port()
set cli to net.tcp_connect("127.0.0.1", port, 5.0)
set acc to srv.accept(5.0)
cli.send("hello")
show acc.receive(4096)
acc.close()
cli.close()
srv.close()

set u1 to net.udp_socket("127.0.0.1", 0)
set u2 to net.udp_socket("127.0.0.1", 0)
u1.send_to("ping", "127.0.0.1", u2.local_port())
set pkt to u2.receive_from(4096)   # {"data", "host", "port"}
```

## Functions

- `net.tcp_server(host, port[, backlog]) -> socket`
- `net.tcp_connect(host, port[, timeout_sec]) -> socket`
- `net.tls_connect(host, port[, timeout_sec[, ca_file]]) -> socket`
- `net.udp_socket([host[, port]]) -> socket`
- `net.resolve(host) -> list[text]`
- Socket methods: `accept([timeout_sec])`, `send(data)`, `receive([max_bytes])`, `send_to(data, host, port)`, `receive_from([max_bytes])`, `set_timeout(sec)`, `set_nonblocking(enable)`, `local_port()`, `is_closed()`, `close()`, `epoll_wait(mask[, timeout_ms])`.

## Async Networking (Linux `epoll`)

Nonblocking tasks integrated with JAV's cooperative `JavTask` scheduler:

- `net.async_connect(host, port[, timeout_sec]) -> task[socket]`
- `net.async_accept(srv[, timeout_sec]) -> task[socket]`
- `net.async_send(sock, data) -> task[number]`
- `net.async_receive(sock[, max_bytes]) -> task[text]`

These tasks check `epoll_wait(..., 0)` per scheduler tick and never block an OS thread while waiting for socket readiness. Note: cooperative async is single-threaded concurrency, not parallel OS multithreading.
