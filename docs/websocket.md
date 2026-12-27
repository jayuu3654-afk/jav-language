# WebSocket Support (`import websocket`) — JAV v1.3.0 (ABI v8)

RFC 6455 WebSocket client and server-side HTTP upgrade implemented in `native/runtime/src/jav_net_v13.c` using OpenSSL 3 (`EVP_Digest` SHA-1, `EVP_EncodeBlock`, `RAND_bytes`, and TLS for `wss://`).

## Supported Features

- `ws://` and `wss://` client connections (`websocket.connect(url[, ca_file[, timeout_sec]])`)
- Server-side HTTP `101 Switching Protocols` upgrade (`websocket.accept(client_socket[, timeout_sec])`)
- Text frames (`send_text`), binary frames (`send_binary`), `ping`, `pong`, and `close([code])`
- Client-side 4-byte masking, unmasked server frames
- 7-bit, 16-bit (`126`), and 64-bit (`127`) payload lengths
- Configurable max message size (`set_max_size(bytes)`, default 10 MB)
- Strict rejection of non-zero RSV bits, unsupported opcodes, unmasked client frames on server, masked server frames on client, and oversized messages

## Example

```jav
import websocket

set ws to websocket.connect("ws://127.0.0.1:8080/chat")
ws.send_text("hello")
set msg to ws.receive()   # {"type", "data", "code"}
show msg["type"]
show msg["data"]
ws.close(1000)
```
