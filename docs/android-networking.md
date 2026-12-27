# Android Networking & Database Portability Matrix — JAV v1.5.0

| Module | Linux x86-64 | Android `arm64-v8a` | Portability Note |
|---|---|---|---|
| HTTP / TLS (`jav_net.c`) | Full (OpenSSL 3) | **Pending NDK** | Requires OpenSSL cross-built for Android Bionic |
| Sockets / `epoll` (`jav_net_v13.c`) | Full | **Pending NDK** | Bionic provides `epoll`, needs cross-compile verification |
| SQLite3 (`jav_db_ipc.c`) | Full (`dlopen libsqlite3.so.0`) | **Pending NDK** | Android ships `/system/lib64/libsqlite.so` or bundled SQLite |
| JSON (`jav_stdlib.c`) | Full (pure C11) | **Portable** | Zero external deps; ready for NDK compile |
| `thread` / `atomic` | Full (pthreads) | **Portable** | Bionic includes pthread in `libc.so` |
