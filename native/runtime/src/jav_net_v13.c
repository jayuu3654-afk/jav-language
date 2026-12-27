#define _XOPEN_SOURCE 700
#define _DEFAULT_SOURCE
#include "jav_rt.h"

#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#ifndef JAV_HAS_OPENSSL
#  if defined(__ANDROID__)
#    define JAV_HAS_OPENSSL 0
#  else
#    define JAV_HAS_OPENSSL 1
#  endif
#endif

#if JAV_HAS_OPENSSL
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <openssl/ssl.h>
#endif
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

/*
 * JAV v1.3.0 Native Networking, TLS, Linux epoll Async Networking & RFC 6455 WebSocket.
 * ABI v8 — Zero Python dependencies.
 */

#define JAV_NET_MAX_TIMEOUT   120.0
#define JAV_NET_DEFAULT_TMOUT 10.0
#define JAV_WS_DEFAULT_MAX    (10 * 1024 * 1024)
#define JAV_WS_GUID           "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

struct JavSocket {
    int64_t refcount;
    int fd;
    int is_udp;
    int is_server;
    int is_unix;
    int closed;
    int nonblocking;
    double timeout_sec;
#if JAV_HAS_OPENSSL
    SSL_CTX *ssl_ctx;
    SSL *ssl;
#endif
    char unix_path[108];
};

struct JavWebSocket {
    int64_t refcount;
    JavSocket *sock;
    int is_client;
    int closed;
    int64_t max_msg_bytes;
};

static int64_t mono_now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000LL + (int64_t)(ts.tv_nsec / 1000000LL);
}

static double clamp_timeout(double t) {
    if (t <= 0.0) return JAV_NET_DEFAULT_TMOUT;
    if (t > JAV_NET_MAX_TIMEOUT) return JAV_NET_MAX_TIMEOUT;
    return t;
}

static int set_fd_nonblock(int fd, int enable) {
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0) return -1;
    if (enable) flags |= O_NONBLOCK;
    else flags &= ~O_NONBLOCK;
    return fcntl(fd, F_SETFL, flags);
}

/* Epoll-backed readiness wait on a single socket fd (handles EINTR + deadline). */
static int wait_fd_epoll(int fd, uint32_t events, int64_t timeout_ms) {
    int ep = epoll_create1(EPOLL_CLOEXEC);
    if (ep < 0) return -1;
    struct epoll_event ev;
    memset(&ev, 0, sizeof(ev));
    ev.events = events;
    ev.data.fd = fd;
    if (epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev) < 0) {
        int saved = errno;
        close(ep);
        errno = saved;
        return -1;
    }
    int64_t deadline = timeout_ms >= 0 ? (mono_now_ms() + timeout_ms) : -1;
    struct epoll_event out;
    int rc = 0;
    for (;;) {
        int wait_ms = -1;
        if (deadline >= 0) {
            int64_t rem = deadline - mono_now_ms();
            if (rem <= 0) { rc = 0; break; }
            wait_ms = rem > 0x7fffffff ? 0x7fffffff : (int)rem;
        }
        rc = epoll_wait(ep, &out, 1, wait_ms);
        if (rc < 0 && errno == EINTR) continue;
        break;
    }
    int saved = errno;
    close(ep);
    errno = saved;
    if (rc > 0) return (int)out.events;
    return rc;
}

static JavSocket *socket_alloc(int fd, int is_udp, int is_server, int is_unix, const char *unix_path) {
    JavSocket *s = (JavSocket *)calloc(1, sizeof(JavSocket));
    if (!s) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    s->refcount = 1;
    s->fd = fd;
    s->is_udp = is_udp;
    s->is_server = is_server;
    s->is_unix = is_unix;
    s->closed = 0;
    s->nonblocking = 0;
    s->timeout_sec = JAV_NET_DEFAULT_TMOUT;
#if JAV_HAS_OPENSSL
    s->ssl_ctx = NULL;
    s->ssl = NULL;
#endif
    if (unix_path && unix_path[0]) {
        snprintf(s->unix_path, sizeof(s->unix_path), "%s", unix_path);
    }
    jav_rt_record_alloc_obj(JAV_TAG_SOCKET);
    return s;
}

/* Internal constructor shared with jav_db_ipc.c for Unix domain sockets */
JavSocket *jav_rt_socket_wrap_fd(int fd, int is_server, int is_unix, const char *unix_path) {
    return socket_alloc(fd, 0, is_server, is_unix, unix_path);
}

int jav_rt_socket_fd(JavSocket *s) {
    return (s && !s->closed) ? s->fd : -1;
}

JavSocket *jav_rt_socket_retain(JavSocket *s) {
    if (!s) return NULL;
    if (jav_rc_load(&s->refcount) <= 0) jav_rt_panic("Use-after-free detected on socket retain.", "<native>", 0);
    jav_rc_inc(&s->refcount);
    return s;
}

int64_t jav_rt_net_close(JavSocket *s) {
    if (!s || s->closed) return 0;
    s->closed = 1;
#if JAV_HAS_OPENSSL
    if (s->ssl) {
        SSL_shutdown(s->ssl);
        SSL_free(s->ssl);
        s->ssl = NULL;
    }
    if (s->ssl_ctx) {
        SSL_CTX_free(s->ssl_ctx);
        s->ssl_ctx = NULL;
    }
#endif
    if (s->fd >= 0) {
        close(s->fd);
        s->fd = -1;
    }
    if (s->is_unix && s->is_server && s->unix_path[0]) {
        unlink(s->unix_path);
        s->unix_path[0] = '\0';
    }
    return 1;
}

void jav_rt_socket_release(JavSocket *s) {
    if (!s) return;
    if (jav_rc_load(&s->refcount) <= 0) jav_rt_panic("Double-free detected on socket release.", "<native>", 0);
    if (jav_rc_dec(&s->refcount) == 0) {
        jav_rt_net_close(s);
        free(s);
        jav_rt_record_free_obj(JAV_TAG_SOCKET);
    }
}

int64_t jav_rt_net_is_closed(JavSocket *s) {
    return (!s || s->closed || s->fd < 0) ? 1 : 0;
}

int64_t jav_rt_net_local_port(JavSocket *s) {
    if (!s || s->closed || s->fd < 0 || s->is_unix) return -1;
    struct sockaddr_storage ss;
    socklen_t slen = sizeof(ss);
    if (getsockname(s->fd, (struct sockaddr *)&ss, &slen) < 0) return -1;
    if (ss.ss_family == AF_INET) return (int64_t)ntohs(((struct sockaddr_in *)&ss)->sin_port);
    if (ss.ss_family == AF_INET6) return (int64_t)ntohs(((struct sockaddr_in6 *)&ss)->sin6_port);
    return -1;
}

int64_t jav_rt_net_set_timeout(JavSocket *s, double timeout_sec, const char *filename, int64_t line) {
    if (!s || s->closed) {
        jav_rt_panic_typed("NetworkError", "Cannot set timeout on a closed socket.", filename, line);
        return 0;
    }
    if (timeout_sec < 0.0 || timeout_sec > JAV_NET_MAX_TIMEOUT) {
        jav_rt_panic_typed("NetworkError", "Socket timeout must be between 0 and 120 seconds.", filename, line);
        return 0;
    }
    s->timeout_sec = timeout_sec;
    return 1;
}

int64_t jav_rt_net_set_nonblocking(JavSocket *s, int64_t enable, const char *filename, int64_t line) {
    if (!s || s->closed) {
        jav_rt_panic_typed("NetworkError", "Cannot configure a closed socket.", filename, line);
        return 0;
    }
    if (set_fd_nonblock(s->fd, enable ? 1 : 0) < 0) {
        jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
        return 0;
    }
    s->nonblocking = enable ? 1 : 0;
    return 1;
}

static int validate_port(int64_t port, int allow_zero, const char *filename, int64_t line) {
    int64_t min_p = allow_zero ? 0 : 1;
    if (port < min_p || port > 65535) {
        char buf[128];
        snprintf(buf, sizeof(buf), "Invalid port %lld (must be %lld..65535).", (long long)port, (long long)min_p);
        jav_rt_panic_typed("NetworkError", buf, filename, line);
        return 0;
    }
    return 1;
}

JavList *jav_rt_net_resolve(JavStr *host, const char *filename, int64_t line) {
    if (!host || host->length == 0) {
        jav_rt_panic_typed("NetworkError", "Host name cannot be empty.", filename, line);
        return jav_rt_list_new(0);
    }
    struct addrinfo hints, *res = NULL;
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    int grc = getaddrinfo(host->data, NULL, &hints, &res);
    if (grc != 0) {
        char buf[256];
        snprintf(buf, sizeof(buf), "DNS resolution failed for '%s': %s", host->data, gai_strerror(grc));
        jav_rt_panic_typed("NetworkError", buf, filename, line);
        return jav_rt_list_new(0);
    }
    JavList *out = jav_rt_list_new(4);
    for (struct addrinfo *ai = res; ai; ai = ai->ai_next) {
        char ip[INET6_ADDRSTRLEN];
        const void *addr_ptr = NULL;
        if (ai->ai_family == AF_INET) addr_ptr = &((struct sockaddr_in *)ai->ai_addr)->sin_addr;
        else if (ai->ai_family == AF_INET6) addr_ptr = &((struct sockaddr_in6 *)ai->ai_addr)->sin6_addr;
        if (addr_ptr && inet_ntop(ai->ai_family, addr_ptr, ip, sizeof(ip))) {
            JavStr *s = jav_rt_str_from_cstr(ip);
            int dup = 0;
            for (int64_t i = 0; i < out->length; i++) {
                if (out->items[i].tag == JAV_TAG_STR && jav_rt_str_eq((JavStr *)(uintptr_t)out->items[i].bits, s)) {
                    dup = 1;
                    break;
                }
            }
            if (!dup) jav_rt_list_append(out, (int64_t)(uintptr_t)s, JAV_TAG_STR);
            jav_rt_str_release(s);
        }
    }
    freeaddrinfo(res);
    return out;
}

JavSocket *jav_rt_net_tcp_server(JavStr *host, int64_t port, int64_t backlog, const char *filename, int64_t line) {
    if (!validate_port(port, 1, filename, line)) return NULL;
    const char *bind_host = (host && host->length > 0) ? host->data : "127.0.0.1";
    int bl = backlog > 0 ? (int)backlog : 16;
    char port_str[16];
    snprintf(port_str, sizeof(port_str), "%lld", (long long)port);

    struct addrinfo hints, *res = NULL;
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    hints.ai_flags = AI_PASSIVE;
    int grc = getaddrinfo(bind_host, port_str, &hints, &res);
    if (grc != 0) {
        char buf[256];
        snprintf(buf, sizeof(buf), "Invalid bind address '%s': %s", bind_host, gai_strerror(grc));
        jav_rt_panic_typed("NetworkError", buf, filename, line);
        return NULL;
    }

    int fd = -1;
    int last_err = 0;
    for (struct addrinfo *ai = res; ai; ai = ai->ai_next) {
        fd = socket(ai->ai_family, ai->ai_socktype | SOCK_CLOEXEC, ai->ai_protocol);
        if (fd < 0) { last_err = errno; continue; }
        int yes = 1;
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes));
        if (bind(fd, ai->ai_addr, ai->ai_addrlen) == 0 && listen(fd, bl) == 0) {
            break;
        }
        last_err = errno;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(res);
    if (fd < 0) {
        char buf[256];
        snprintf(buf, sizeof(buf), "Failed to bind TCP server on %s:%lld: %s", bind_host, (long long)port, strerror(last_err ? last_err : EADDRNOTAVAIL));
        jav_rt_panic_typed("NetworkError", buf, filename, line);
        return NULL;
    }
    return socket_alloc(fd, 0, 1, 0, NULL);
}

static int connect_tcp_fd(const char *host, int64_t port, double timeout_sec, char *err_buf, size_t err_sz) {
    char port_str[16];
    snprintf(port_str, sizeof(port_str), "%lld", (long long)port);
    struct addrinfo hints, *res = NULL;
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    int grc = getaddrinfo(host, port_str, &hints, &res);
    if (grc != 0) {
        snprintf(err_buf, err_sz, "DNS lookup failed for '%s': %s", host, gai_strerror(grc));
        return -1;
    }
    int64_t tm_ms = (int64_t)(clamp_timeout(timeout_sec) * 1000.0);
    int fd = -1;
    int last_err = ECONNREFUSED;
    for (struct addrinfo *ai = res; ai; ai = ai->ai_next) {
        fd = socket(ai->ai_family, ai->ai_socktype | SOCK_CLOEXEC, ai->ai_protocol);
        if (fd < 0) { last_err = errno; continue; }
        set_fd_nonblock(fd, 1);
        int rc = connect(fd, ai->ai_addr, ai->ai_addrlen);
        if (rc == 0) {
            set_fd_nonblock(fd, 0);
            break;
        }
        if (errno == EINPROGRESS) {
            int ev = wait_fd_epoll(fd, EPOLLOUT | EPOLLERR | EPOLLHUP, tm_ms);
            if (ev > 0) {
                int so_err = 0;
                socklen_t sl = sizeof(so_err);
                if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &so_err, &sl) == 0 && so_err == 0) {
                    set_fd_nonblock(fd, 0);
                    break;
                }
                last_err = so_err ? so_err : ECONNREFUSED;
            } else if (ev == 0) {
                last_err = ETIMEDOUT;
            } else {
                last_err = errno;
            }
        } else {
            last_err = errno;
        }
        close(fd);
        fd = -1;
    }
    freeaddrinfo(res);
    if (fd < 0) {
        snprintf(err_buf, err_sz, "TCP connect to %s:%lld failed: %s", host, (long long)port, strerror(last_err));
    }
    return fd;
}

JavSocket *jav_rt_net_tcp_connect(JavStr *host, int64_t port, double timeout_sec, const char *filename, int64_t line) {
    if (!host || host->length == 0) {
        jav_rt_panic_typed("NetworkError", "Host name cannot be empty.", filename, line);
        return NULL;
    }
    if (!validate_port(port, 0, filename, line)) return NULL;
    char err[256];
    int fd = connect_tcp_fd(host->data, port, timeout_sec, err, sizeof(err));
    if (fd < 0) {
        jav_rt_panic_typed("NetworkError", err, filename, line);
        return NULL;
    }
    JavSocket *s = socket_alloc(fd, 0, 0, 0, NULL);
    s->timeout_sec = clamp_timeout(timeout_sec);
    return s;
}

static int perform_tls_handshake(JavSocket *s, const char *host, const char *ca_file, double timeout_sec, char *err_buf, size_t err_sz) {
#if !JAV_HAS_OPENSSL
    (void)s; (void)host; (void)ca_file; (void)timeout_sec;
    snprintf(err_buf, err_sz, "TLS requires OpenSSL 3 bundled for Android (set JAV_ANDROID_OPENSSL_DIR).");
    return 0;
#else
    SSL_CTX *ctx = SSL_CTX_new(TLS_client_method());
    if (!ctx) {
        snprintf(err_buf, err_sz, "Failed to initialize OpenSSL TLS context.");
        return 0;
    }
    SSL_CTX_set_min_proto_version(ctx, TLS1_2_VERSION);
    SSL_CTX_set_verify(ctx, SSL_VERIFY_PEER, NULL);
    if (ca_file && ca_file[0]) {
        if (SSL_CTX_load_verify_locations(ctx, ca_file, NULL) != 1) {
            snprintf(err_buf, err_sz, "Failed to load CA certificate file: %s", ca_file);
            SSL_CTX_free(ctx);
            return 0;
        }
    } else {
        if (SSL_CTX_set_default_verify_paths(ctx) != 1) {
            snprintf(err_buf, err_sz, "Failed to load system CA certificate store.");
            SSL_CTX_free(ctx);
            return 0;
        }
    }
    SSL *ssl = SSL_new(ctx);
    if (!ssl) {
        snprintf(err_buf, err_sz, "Failed to create SSL session.");
        SSL_CTX_free(ctx);
        return 0;
    }
    SSL_set_tlsext_host_name(ssl, host);
    X509_VERIFY_PARAM *param = SSL_get0_param(ssl);
    struct in_addr v4;
    struct in6_addr v6;
    if (inet_pton(AF_INET, host, &v4) == 1 || inet_pton(AF_INET6, host, &v6) == 1) {
        X509_VERIFY_PARAM_set1_ip_asc(param, host);
    } else {
        SSL_set1_host(ssl, host);
    }
    SSL_set_fd(ssl, s->fd);
    set_fd_nonblock(s->fd, 1);

    int64_t deadline = mono_now_ms() + (int64_t)(clamp_timeout(timeout_sec) * 1000.0);
    int ok = 0;
    for (;;) {
        int rc = SSL_connect(ssl);
        if (rc == 1) { ok = 1; break; }
        int ssl_err = SSL_get_error(ssl, rc);
        int64_t rem = deadline - mono_now_ms();
        if (rem <= 0) {
            snprintf(err_buf, err_sz, "TLS handshake timed out.");
            break;
        }
        if (ssl_err == SSL_ERROR_WANT_READ || ssl_err == SSL_ERROR_WANT_WRITE) {
            uint32_t ev = (ssl_err == SSL_ERROR_WANT_READ) ? EPOLLIN : EPOLLOUT;
            int wrc = wait_fd_epoll(s->fd, ev | EPOLLERR | EPOLLHUP, rem);
            if (wrc == 0) { snprintf(err_buf, err_sz, "TLS handshake timed out."); break; }
            if (wrc < 0) { snprintf(err_buf, err_sz, "TLS epoll wait failed: %s", strerror(errno)); break; }
            continue;
        }
        long vr = SSL_get_verify_result(ssl);
        if (vr != X509_V_OK) {
            snprintf(err_buf, err_sz, "TLS certificate verification failed: %s", X509_verify_cert_error_string(vr));
        } else {
            unsigned long ecode = ERR_get_error();
            char eb[160];
            ERR_error_string_n(ecode, eb, sizeof(eb));
            snprintf(err_buf, err_sz, "TLS handshake failed: %s", ecode ? eb : "connection rejected");
        }
        break;
    }
    set_fd_nonblock(s->fd, 0);
    if (!ok) {
        SSL_free(ssl);
        SSL_CTX_free(ctx);
        return 0;
    }
    s->ssl_ctx = ctx;
    s->ssl = ssl;
    return 1;
#endif
}

JavSocket *jav_rt_net_tls_connect(JavStr *host, int64_t port, double timeout_sec, JavStr *ca_file, const char *filename, int64_t line) {
#if !JAV_HAS_OPENSSL
    (void)host; (void)port; (void)timeout_sec; (void)ca_file;
    jav_rt_panic_typed("TLSError", "TLS requires OpenSSL 3 bundled for Android (set JAV_ANDROID_OPENSSL_DIR).", filename, line);
    return NULL;
#else
    if (!host || host->length == 0) {
        jav_rt_panic_typed("TLSError", "TLS host cannot be empty.", filename, line);
        return NULL;
    }
    if (!validate_port(port, 0, filename, line)) return NULL;
    double tm = clamp_timeout(timeout_sec);
    char err[256];
    int fd = connect_tcp_fd(host->data, port, tm, err, sizeof(err));
    if (fd < 0) {
        jav_rt_panic_typed("NetworkError", err, filename, line);
        return NULL;
    }
    JavSocket *s = socket_alloc(fd, 0, 0, 0, NULL);
    s->timeout_sec = tm;
    const char *ca = (ca_file && ca_file->length > 0) ? ca_file->data : NULL;
    if (!perform_tls_handshake(s, host->data, ca, tm, err, sizeof(err))) {
        jav_rt_socket_release(s);
        jav_rt_panic_typed("TLSError", err, filename, line);
        return NULL;
    }
    return s;
#endif
}

JavSocket *jav_rt_net_udp_socket(JavStr *host, int64_t port, const char *filename, int64_t line) {
    if (!validate_port(port, 1, filename, line)) return NULL;
    const char *bind_host = (host && host->length > 0) ? host->data : "127.0.0.1";
    char port_str[16];
    snprintf(port_str, sizeof(port_str), "%lld", (long long)port);
    struct addrinfo hints, *res = NULL;
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_DGRAM;
    hints.ai_flags = AI_PASSIVE;
    int grc = getaddrinfo(bind_host, port_str, &hints, &res);
    if (grc != 0) {
        char buf[256];
        snprintf(buf, sizeof(buf), "Invalid UDP address '%s': %s", bind_host, gai_strerror(grc));
        jav_rt_panic_typed("NetworkError", buf, filename, line);
        return NULL;
    }
    int fd = -1;
    int last_err = 0;
    for (struct addrinfo *ai = res; ai; ai = ai->ai_next) {
        fd = socket(ai->ai_family, ai->ai_socktype | SOCK_CLOEXEC, ai->ai_protocol);
        if (fd < 0) { last_err = errno; continue; }
        if (bind(fd, ai->ai_addr, ai->ai_addrlen) == 0) break;
        last_err = errno;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(res);
    if (fd < 0) {
        char buf[256];
        snprintf(buf, sizeof(buf), "Failed to bind UDP socket on %s:%lld: %s", bind_host, (long long)port, strerror(last_err));
        jav_rt_panic_typed("NetworkError", buf, filename, line);
        return NULL;
    }
    return socket_alloc(fd, 1, 0, 0, NULL);
}

JavSocket *jav_rt_net_accept(JavSocket *srv, double timeout_sec, const char *filename, int64_t line) {
    if (!srv || srv->closed || !srv->is_server) {
        jav_rt_panic_typed("NetworkError", "accept() requires an open server socket.", filename, line);
        return NULL;
    }
    int64_t tm_ms = (int64_t)(clamp_timeout(timeout_sec > 0.0 ? timeout_sec : srv->timeout_sec) * 1000.0);
    int ev = wait_fd_epoll(srv->fd, EPOLLIN | EPOLLERR | EPOLLHUP, tm_ms);
    if (ev == 0) {
        jav_rt_panic_typed("TimeoutError", "Timed out waiting for incoming connection.", filename, line);
        return NULL;
    }
    if (ev < 0) {
        jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
        return NULL;
    }
    int cfd = -1;
    do {
        cfd = accept(srv->fd, NULL, NULL);
    } while (cfd < 0 && errno == EINTR);
    if (cfd < 0) {
        jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
        return NULL;
    }
    fcntl(cfd, F_SETFD, FD_CLOEXEC);
    JavSocket *c = socket_alloc(cfd, 0, 0, srv->is_unix, NULL);
    c->timeout_sec = srv->timeout_sec;
    return c;
}

static int raw_send_all(JavSocket *s, const void *buf, size_t len, const char *filename, int64_t line) {
    if (!s || s->closed || s->fd < 0) {
        jav_rt_panic_typed("NetworkError", "Cannot send on a closed socket.", filename, line);
        return -1;
    }
    const uint8_t *p = (const uint8_t *)buf;
    size_t sent = 0;
    int64_t deadline = mono_now_ms() + (int64_t)(clamp_timeout(s->timeout_sec) * 1000.0);
    while (sent < len) {
#if JAV_HAS_OPENSSL
        if (s->ssl) {
            int n = SSL_write(s->ssl, p + sent, (int)(len - sent));
            if (n > 0) { sent += (size_t)n; continue; }
            int se = SSL_get_error(s->ssl, n);
            int64_t rem = deadline - mono_now_ms();
            if (rem <= 0) { jav_rt_panic_typed("TimeoutError", "TLS send timed out.", filename, line); return -1; }
            if (se == SSL_ERROR_WANT_READ || se == SSL_ERROR_WANT_WRITE) {
                wait_fd_epoll(s->fd, se == SSL_ERROR_WANT_READ ? EPOLLIN : EPOLLOUT, rem);
                continue;
            }
            jav_rt_panic_typed("NetworkError", "TLS send failed.", filename, line);
            return -1;
        }
#endif
        int64_t rem = deadline - mono_now_ms();
        if (rem <= 0) { jav_rt_panic_typed("TimeoutError", "Socket send timed out.", filename, line); return -1; }
        int ev = wait_fd_epoll(s->fd, EPOLLOUT | EPOLLERR | EPOLLHUP, rem);
        if (ev == 0) { jav_rt_panic_typed("TimeoutError", "Socket send timed out.", filename, line); return -1; }
        if (ev < 0) { jav_rt_panic_typed("NetworkError", strerror(errno), filename, line); return -1; }
        ssize_t n = send(s->fd, p + sent, len - sent, MSG_NOSIGNAL);
        if (n < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) continue;
            jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
            return -1;
        }
        sent += (size_t)n;
    }
    return (int)sent;
}

static ssize_t raw_recv_some(JavSocket *s, void *buf, size_t max_bytes, const char *filename, int64_t line) {
    if (!s || s->closed || s->fd < 0) {
        jav_rt_panic_typed("NetworkError", "Cannot receive from a closed socket.", filename, line);
        return -1;
    }
    int64_t tm_ms = (int64_t)(clamp_timeout(s->timeout_sec) * 1000.0);
#if JAV_HAS_OPENSSL
    if (s->ssl) {
        int64_t deadline = mono_now_ms() + tm_ms;
        for (;;) {
            if (SSL_pending(s->ssl) > 0) {
                int n = SSL_read(s->ssl, buf, (int)max_bytes);
                if (n >= 0) return n;
            }
            int64_t rem = deadline - mono_now_ms();
            if (rem <= 0) { jav_rt_panic_typed("TimeoutError", "TLS receive timed out.", filename, line); return -1; }
            int ev = wait_fd_epoll(s->fd, EPOLLIN | EPOLLERR | EPOLLHUP, rem);
            if (ev == 0) { jav_rt_panic_typed("TimeoutError", "TLS receive timed out.", filename, line); return -1; }
            int n = SSL_read(s->ssl, buf, (int)max_bytes);
            if (n > 0) return n;
            int se = SSL_get_error(s->ssl, n);
            if (se == SSL_ERROR_ZERO_RETURN) return 0;
            if (se == SSL_ERROR_WANT_READ || se == SSL_ERROR_WANT_WRITE) continue;
            if (n == 0) return 0;
            jav_rt_panic_typed("NetworkError", "TLS receive failed.", filename, line);
            return -1;
        }
    }
#endif
    int ev = wait_fd_epoll(s->fd, EPOLLIN | EPOLLERR | EPOLLHUP, tm_ms);
    if (ev == 0) {
        jav_rt_panic_typed("TimeoutError", "Socket receive timed out.", filename, line);
        return -1;
    }
    if (ev < 0) {
        jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
        return -1;
    }
    ssize_t n;
    do {
        n = recv(s->fd, buf, max_bytes, 0);
    } while (n < 0 && errno == EINTR);
    if (n < 0) {
        if (errno == EAGAIN || errno == EWOULDBLOCK) return 0;
        jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
        return -1;
    }
    return n;
}

static int raw_recv_exact(JavSocket *s, uint8_t *buf, size_t n, const char *filename, int64_t line) {
    size_t got = 0;
    while (got < n) {
        ssize_t r = raw_recv_some(s, buf + got, n - got, filename, line);
        if (r <= 0) return -1;
        got += (size_t)r;
    }
    return 0;
}

int64_t jav_rt_net_send(JavSocket *s, JavStr *data, const char *filename, int64_t line) {
    if (!data) return 0;
    int sent = raw_send_all(s, data->data, (size_t)data->length, filename, line);
    return sent < 0 ? 0 : (int64_t)sent;
}

JavStr *jav_rt_net_receive(JavSocket *s, int64_t max_bytes, const char *filename, int64_t line) {
    int64_t want = max_bytes > 0 ? max_bytes : 4096;
    if (want > 16 * 1024 * 1024) want = 16 * 1024 * 1024;
    char *buf = (char *)malloc((size_t)want);
    if (!buf) { jav_rt_panic("Out of memory.", filename, line); return jav_rt_str_from_cstr(""); }
    ssize_t n = raw_recv_some(s, buf, (size_t)want, filename, line);
    JavStr *res = (n > 0) ? jav_rt_str_from_len(buf, (int64_t)n) : jav_rt_str_from_cstr("");
    free(buf);
    return res;
}

int64_t jav_rt_net_send_to(JavSocket *s, JavStr *data, JavStr *host, int64_t port, const char *filename, int64_t line) {
    if (!s || s->closed || !s->is_udp) {
        jav_rt_panic_typed("NetworkError", "send_to() requires an open UDP socket.", filename, line);
        return 0;
    }
    if (!validate_port(port, 0, filename, line)) return 0;
    char port_str[16];
    snprintf(port_str, sizeof(port_str), "%lld", (long long)port);
    struct addrinfo hints, *res = NULL;
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_DGRAM;
    int grc = getaddrinfo(host ? host->data : "", port_str, &hints, &res);
    if (grc != 0) {
        jav_rt_panic_typed("NetworkError", gai_strerror(grc), filename, line);
        return 0;
    }
    ssize_t n;
    do {
        n = sendto(s->fd, data ? data->data : "", data ? (size_t)data->length : 0, 0, res->ai_addr, res->ai_addrlen);
    } while (n < 0 && errno == EINTR);
    freeaddrinfo(res);
    if (n < 0) {
        jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
        return 0;
    }
    return (int64_t)n;
}

JavDict *jav_rt_net_receive_from(JavSocket *s, int64_t max_bytes, const char *filename, int64_t line) {
    JavDict *out = jav_rt_dict_new(4);
    if (!s || s->closed || !s->is_udp) {
        jav_rt_panic_typed("NetworkError", "receive_from() requires an open UDP socket.", filename, line);
        return out;
    }
    int64_t want = max_bytes > 0 ? max_bytes : 4096;
    if (want > 65536) want = 65536;
    int64_t tm_ms = (int64_t)(clamp_timeout(s->timeout_sec) * 1000.0);
    int ev = wait_fd_epoll(s->fd, EPOLLIN | EPOLLERR | EPOLLHUP, tm_ms);
    if (ev == 0) {
        jav_rt_panic_typed("TimeoutError", "UDP receive timed out.", filename, line);
        return out;
    }
    if (ev < 0) {
        jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
        return out;
    }
    char *buf = (char *)malloc((size_t)want);
    struct sockaddr_storage ss;
    socklen_t slen = sizeof(ss);
    ssize_t n;
    do {
        n = recvfrom(s->fd, buf, (size_t)want, 0, (struct sockaddr *)&ss, &slen);
    } while (n < 0 && errno == EINTR);
    if (n < 0) {
        free(buf);
        jav_rt_panic_typed("NetworkError", strerror(errno), filename, line);
        return out;
    }
    char ip[INET6_ADDRSTRLEN] = "";
    int64_t port = 0;
    if (ss.ss_family == AF_INET) {
        inet_ntop(AF_INET, &((struct sockaddr_in *)&ss)->sin_addr, ip, sizeof(ip));
        port = ntohs(((struct sockaddr_in *)&ss)->sin_port);
    } else if (ss.ss_family == AF_INET6) {
        inet_ntop(AF_INET6, &((struct sockaddr_in6 *)&ss)->sin6_addr, ip, sizeof(ip));
        port = ntohs(((struct sockaddr_in6 *)&ss)->sin6_port);
    }
    JavStr *kd = jav_rt_str_from_cstr("data");
    JavStr *vd = jav_rt_str_from_len(buf, n);
    JavStr *kh = jav_rt_str_from_cstr("host");
    JavStr *vh = jav_rt_str_from_cstr(ip);
    JavStr *kp = jav_rt_str_from_cstr("port");
    jav_rt_dict_set(out, (int64_t)(uintptr_t)kd, JAV_TAG_STR, (int64_t)(uintptr_t)vd, JAV_TAG_STR, filename, line);
    jav_rt_dict_set(out, (int64_t)(uintptr_t)kh, JAV_TAG_STR, (int64_t)(uintptr_t)vh, JAV_TAG_STR, filename, line);
    jav_rt_dict_set(out, (int64_t)(uintptr_t)kp, JAV_TAG_STR, port, JAV_TAG_I64, filename, line);
    jav_rt_str_release(kd); jav_rt_str_release(vd);
    jav_rt_str_release(kh); jav_rt_str_release(vh);
    jav_rt_str_release(kp);
    free(buf);
    return out;
}

int64_t jav_rt_net_epoll_wait(JavSocket *s, int64_t events_mask, int64_t timeout_ms, const char *filename, int64_t line) {
    if (!s || s->closed || s->fd < 0) {
        jav_rt_panic_typed("NetworkError", "epoll_wait requires an open socket.", filename, line);
        return 0;
    }
    uint32_t ev = 0;
    if (events_mask & 1) ev |= EPOLLIN;
    if (events_mask & 2) ev |= EPOLLOUT;
    if (ev == 0) ev = EPOLLIN;
    int rc = wait_fd_epoll(s->fd, ev | EPOLLERR | EPOLLHUP, timeout_ms);
    if (rc <= 0) return 0;
    int64_t out = 0;
    if (rc & EPOLLIN) out |= 1;
    if (rc & EPOLLOUT) out |= 2;
    if (rc & (EPOLLERR | EPOLLHUP)) out |= 4;
    return out;
}

/* ---------- Linux epoll-backed Async Networking Tasks ---------- */

typedef struct AsyncNetCtx {
    int epfd;
    int fd;
    int owns_fd;
    int64_t deadline_ms;
    JavSocket *sock;
    JavStr *send_buf;
    int64_t sent;
    int64_t max_bytes;
} AsyncNetCtx;

static void async_net_cleanup(void *raw) {
    AsyncNetCtx *c = (AsyncNetCtx *)raw;
    if (!c) return;
    if (c->epfd >= 0) close(c->epfd);
    if (c->owns_fd && c->fd >= 0) close(c->fd);
    if (c->sock) jav_rt_socket_release(c->sock);
    if (c->send_buf) jav_rt_str_release(c->send_buf);
    free(c);
}

static int async_net_register_epoll(AsyncNetCtx *c, int fd, uint32_t ev) {
    c->epfd = epoll_create1(EPOLL_CLOEXEC);
    if (c->epfd < 0) return -1;
    struct epoll_event e;
    memset(&e, 0, sizeof(e));
    e.events = ev | EPOLLERR | EPOLLHUP;
    e.data.fd = fd;
    if (epoll_ctl(c->epfd, EPOLL_CTL_ADD, fd, &e) < 0) {
        close(c->epfd);
        c->epfd = -1;
        return -1;
    }
    return 0;
}

/* Transfer initial refcount of a freshly allocated JavTask to the caller
 * (jav_rt_task_spawn retains for both scheduler and return value). */
static JavTask *spawn_owned_task(JavTask *t) {
    if (!t) return NULL;
    JavTask *ret = jav_rt_task_spawn(t);
    jav_rt_task_release(t);
    return ret;
}

static int64_t step_async_connect(JavTask *t) {
    AsyncNetCtx *c = (AsyncNetCtx *)t->user_ctx;
    if (t->cancelled) { jav_rt_task_cancel(t); return 1; }
    if (mono_now_ms() >= c->deadline_ms) { jav_rt_task_fail(t, "TimeoutError", "Async TCP connect timed out."); return 1; }
    struct epoll_event ev;
    int rc = epoll_wait(c->epfd, &ev, 1, 0);
    if (rc == 0) return 0; /* nonblocking yield */
    if (rc < 0) {
        if (errno == EINTR) return 0;
        jav_rt_task_fail(t, "NetworkError", strerror(errno));
        return 1;
    }
    int so_err = 0;
    socklen_t sl = sizeof(so_err);
    if (getsockopt(c->fd, SOL_SOCKET, SO_ERROR, &so_err, &sl) != 0 || so_err != 0) {
        jav_rt_task_fail(t, "NetworkError", strerror(so_err ? so_err : ECONNREFUSED));
        return 1;
    }
    int fd = c->fd;
    c->owns_fd = 0;
    c->fd = -1;
    set_fd_nonblock(fd, 0);
    JavSocket *sock = socket_alloc(fd, 0, 0, 0, NULL);
    jav_rt_task_complete(t, (int64_t)(uintptr_t)sock, JAV_TAG_SOCKET);
    jav_rt_socket_release(sock);
    return 1;
}

JavTask *jav_rt_net_async_connect(JavStr *host, int64_t port, double timeout_sec, const char *filename, int64_t line) {
    if (!host || host->length == 0 || !validate_port(port, 0, filename, line)) {
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", "Invalid host or port for async_connect.");
        return spawn_owned_task(ft);
    }
    char port_str[16];
    snprintf(port_str, sizeof(port_str), "%lld", (long long)port);
    struct addrinfo hints, *res = NULL;
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    int grc = getaddrinfo(host->data, port_str, &hints, &res);
    if (grc != 0) {
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", gai_strerror(grc));
        return spawn_owned_task(ft);
    }
    int fd = socket(res->ai_family, res->ai_socktype | SOCK_CLOEXEC, res->ai_protocol);
    if (fd < 0) {
        freeaddrinfo(res);
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", strerror(errno));
        return spawn_owned_task(ft);
    }
    set_fd_nonblock(fd, 1);
    int rc = connect(fd, res->ai_addr, res->ai_addrlen);
    int c_err = errno;
    freeaddrinfo(res);
    if (rc == 0) {
        set_fd_nonblock(fd, 0);
        JavSocket *sock = socket_alloc(fd, 0, 0, 0, NULL);
        JavTask *t = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_complete(t, (int64_t)(uintptr_t)sock, JAV_TAG_SOCKET);
        jav_rt_socket_release(sock);
        return spawn_owned_task(t);
    }
    if (c_err != EINPROGRESS) {
        close(fd);
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", strerror(c_err));
        return spawn_owned_task(ft);
    }
    AsyncNetCtx *c = (AsyncNetCtx *)calloc(1, sizeof(AsyncNetCtx));
    c->epfd = -1;
    c->fd = fd;
    c->owns_fd = 1;
    c->deadline_ms = mono_now_ms() + (int64_t)(clamp_timeout(timeout_sec) * 1000.0);
    if (async_net_register_epoll(c, fd, EPOLLOUT) < 0) {
        async_net_cleanup(c);
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", "epoll setup failed.");
        return spawn_owned_task(ft);
    }
    JavTask *t = jav_rt_task_new(step_async_connect, c, async_net_cleanup);
    t->wait_fd = fd;
    t->wait_events = POLLOUT;
    t->wake_at_ms = c->deadline_ms;
    return spawn_owned_task(t);
}

static int64_t step_async_accept(JavTask *t) {
    AsyncNetCtx *c = (AsyncNetCtx *)t->user_ctx;
    if (t->cancelled) { jav_rt_task_cancel(t); return 1; }
    if (!c->sock || c->sock->closed) { jav_rt_task_fail(t, "NetworkError", "Server socket closed."); return 1; }
    if (mono_now_ms() >= c->deadline_ms) { jav_rt_task_fail(t, "TimeoutError", "Async accept timed out."); return 1; }
    struct epoll_event ev;
    int rc = epoll_wait(c->epfd, &ev, 1, 0);
    if (rc == 0) return 0;
    if (rc < 0) { if (errno == EINTR) return 0; jav_rt_task_fail(t, "NetworkError", strerror(errno)); return 1; }
    int cfd = accept(c->sock->fd, NULL, NULL);
    if (cfd < 0) {
        if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) return 0;
        jav_rt_task_fail(t, "NetworkError", strerror(errno));
        return 1;
    }
    fcntl(cfd, F_SETFD, FD_CLOEXEC);
    JavSocket *client = socket_alloc(cfd, 0, 0, c->sock->is_unix, NULL);
    jav_rt_task_complete(t, (int64_t)(uintptr_t)client, JAV_TAG_SOCKET);
    jav_rt_socket_release(client);
    return 1;
}

JavTask *jav_rt_net_async_accept(JavSocket *srv, double timeout_sec, const char *filename, int64_t line) {
    (void)filename; (void)line;
    if (!srv || srv->closed || !srv->is_server) {
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", "async_accept requires an open server socket.");
        return spawn_owned_task(ft);
    }
    AsyncNetCtx *c = (AsyncNetCtx *)calloc(1, sizeof(AsyncNetCtx));
    c->epfd = -1;
    c->fd = -1;
    c->sock = jav_rt_socket_retain(srv);
    c->deadline_ms = mono_now_ms() + (int64_t)(clamp_timeout(timeout_sec) * 1000.0);
    if (async_net_register_epoll(c, srv->fd, EPOLLIN) < 0) {
        async_net_cleanup(c);
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", "epoll setup failed.");
        return spawn_owned_task(ft);
    }
    JavTask *t = jav_rt_task_new(step_async_accept, c, async_net_cleanup);
    t->wait_fd = srv->fd;
    t->wait_events = POLLIN;
    t->wake_at_ms = c->deadline_ms;
    return spawn_owned_task(t);
}

static int64_t step_async_send(JavTask *t) {
    AsyncNetCtx *c = (AsyncNetCtx *)t->user_ctx;
    if (t->cancelled) { jav_rt_task_cancel(t); return 1; }
    if (!c->sock || c->sock->closed) { jav_rt_task_fail(t, "NetworkError", "Socket closed."); return 1; }
    if (mono_now_ms() >= c->deadline_ms) { jav_rt_task_fail(t, "TimeoutError", "Async send timed out."); return 1; }
    struct epoll_event ev;
    int rc = epoll_wait(c->epfd, &ev, 1, 0);
    if (rc == 0) return 0;
    if (rc < 0) { if (errno == EINTR) return 0; jav_rt_task_fail(t, "NetworkError", strerror(errno)); return 1; }
    int64_t rem = c->send_buf->length - c->sent;
    ssize_t n = send(c->sock->fd, c->send_buf->data + c->sent, (size_t)rem, MSG_NOSIGNAL | MSG_DONTWAIT);
    if (n < 0) {
        if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) return 0;
        jav_rt_task_fail(t, "NetworkError", strerror(errno));
        return 1;
    }
    c->sent += (int64_t)n;
    if (c->sent >= c->send_buf->length) {
        jav_rt_task_complete(t, c->sent, JAV_TAG_I64);
        return 1;
    }
    return 0;
}

JavTask *jav_rt_net_async_send(JavSocket *s, JavStr *data, const char *filename, int64_t line) {
    (void)filename; (void)line;
    if (!s || s->closed) {
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", "async_send requires an open socket.");
        return spawn_owned_task(ft);
    }
    AsyncNetCtx *c = (AsyncNetCtx *)calloc(1, sizeof(AsyncNetCtx));
    c->epfd = -1;
    c->fd = -1;
    c->sock = jav_rt_socket_retain(s);
    c->send_buf = data ? jav_rt_str_retain(data) : jav_rt_str_from_cstr("");
    c->deadline_ms = mono_now_ms() + (int64_t)(clamp_timeout(s->timeout_sec) * 1000.0);
    if (async_net_register_epoll(c, s->fd, EPOLLOUT) < 0) {
        async_net_cleanup(c);
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", "epoll setup failed.");
        return spawn_owned_task(ft);
    }
    JavTask *t = jav_rt_task_new(step_async_send, c, async_net_cleanup);
    t->wait_fd = s->fd;
    t->wait_events = POLLOUT;
    t->wake_at_ms = c->deadline_ms;
    return spawn_owned_task(t);
}

static int64_t step_async_receive(JavTask *t) {
    AsyncNetCtx *c = (AsyncNetCtx *)t->user_ctx;
    if (t->cancelled) { jav_rt_task_cancel(t); return 1; }
    if (!c->sock || c->sock->closed) { jav_rt_task_fail(t, "NetworkError", "Socket closed."); return 1; }
    if (mono_now_ms() >= c->deadline_ms) { jav_rt_task_fail(t, "TimeoutError", "Async receive timed out."); return 1; }
    struct epoll_event ev;
    int rc = epoll_wait(c->epfd, &ev, 1, 0);
    if (rc == 0) return 0;
    if (rc < 0) { if (errno == EINTR) return 0; jav_rt_task_fail(t, "NetworkError", strerror(errno)); return 1; }
    char *buf = (char *)malloc((size_t)c->max_bytes);
    if (!buf) { jav_rt_task_fail(t, "MemoryError", "Out of memory."); return 1; }
    ssize_t n = recv(c->sock->fd, buf, (size_t)c->max_bytes, MSG_DONTWAIT);
    if (n < 0) {
        free(buf);
        if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) return 0;
        jav_rt_task_fail(t, "NetworkError", strerror(errno));
        return 1;
    }
    JavStr *res = (n > 0) ? jav_rt_str_from_len(buf, (int64_t)n) : jav_rt_str_from_cstr("");
    free(buf);
    jav_rt_task_complete(t, (int64_t)(uintptr_t)res, JAV_TAG_STR);
    jav_rt_str_release(res);
    return 1;
}

JavTask *jav_rt_net_async_receive(JavSocket *s, int64_t max_bytes, const char *filename, int64_t line) {
    (void)filename; (void)line;
    if (!s || s->closed) {
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", "async_receive requires an open socket.");
        return spawn_owned_task(ft);
    }
    int64_t want = max_bytes > 0 ? max_bytes : 4096;
    if (want > 16 * 1024 * 1024) want = 16 * 1024 * 1024;
    AsyncNetCtx *c = (AsyncNetCtx *)calloc(1, sizeof(AsyncNetCtx));
    c->epfd = -1;
    c->fd = -1;
    c->sock = jav_rt_socket_retain(s);
    c->max_bytes = want;
    c->deadline_ms = mono_now_ms() + (int64_t)(clamp_timeout(s->timeout_sec) * 1000.0);
    if (async_net_register_epoll(c, s->fd, EPOLLIN) < 0) {
        async_net_cleanup(c);
        JavTask *ft = jav_rt_task_new(NULL, NULL, NULL);
        jav_rt_task_fail(ft, "NetworkError", "epoll setup failed.");
        return spawn_owned_task(ft);
    }
    JavTask *t = jav_rt_task_new(step_async_receive, c, async_net_cleanup);
    t->wait_fd = s->fd;
    t->wait_events = POLLIN;
    t->wake_at_ms = c->deadline_ms;
    return spawn_owned_task(t);
}

/* ---------- RFC 6455 WebSocket (Client & Server Upgrade) ---------- */

#if !JAV_HAS_OPENSSL
static uint32_t jav_rotl32(uint32_t x, int n) { return (x << n) | (x >> (32 - n)); }

static void jav_sha1(const uint8_t *data, size_t len, uint8_t out[20]) {
    uint32_t h0 = 0x67452301u, h1 = 0xEFCDAB89u, h2 = 0x98BADCFEu, h3 = 0x10325476u, h4 = 0xC3D2E1F0u;
    size_t padded = ((len + 9 + 63) / 64) * 64;
    uint8_t *buf = (uint8_t *)calloc(1, padded);
    if (!buf) return;
    memcpy(buf, data, len);
    buf[len] = 0x80;
    uint64_t bit_len = (uint64_t)len * 8ULL;
    for (int i = 0; i < 8; i++) buf[padded - 1 - i] = (uint8_t)(bit_len >> (i * 8));
    for (size_t off = 0; off < padded; off += 64) {
        uint32_t w[80];
        for (int i = 0; i < 16; i++) {
            w[i] = ((uint32_t)buf[off + i*4] << 24) | ((uint32_t)buf[off + i*4 + 1] << 16)
                 | ((uint32_t)buf[off + i*4 + 2] << 8) | (uint32_t)buf[off + i*4 + 3];
        }
        for (int i = 16; i < 80; i++) w[i] = jav_rotl32(w[i-3] ^ w[i-8] ^ w[i-14] ^ w[i-16], 1);
        uint32_t a = h0, b = h1, c = h2, d = h3, e = h4;
        for (int i = 0; i < 80; i++) {
            uint32_t f, k;
            if (i < 20)      { f = (b & c) | ((~b) & d); k = 0x5A827999u; }
            else if (i < 40) { f = b ^ c ^ d;            k = 0x6ED9EBA1u; }
            else if (i < 60) { f = (b & c) | (b & d) | (c & d); k = 0x8F1BBCDCu; }
            else             { f = b ^ c ^ d;            k = 0xCA62C1D6u; }
            uint32_t tmp = jav_rotl32(a, 5) + f + e + k + w[i];
            e = d; d = c; c = jav_rotl32(b, 30); b = a; a = tmp;
        }
        h0 += a; h1 += b; h2 += c; h3 += d; h4 += e;
    }
    free(buf);
    uint32_t hs[5] = {h0, h1, h2, h3, h4};
    for (int i = 0; i < 5; i++) {
        out[i*4]   = (uint8_t)(hs[i] >> 24);
        out[i*4+1] = (uint8_t)(hs[i] >> 16);
        out[i*4+2] = (uint8_t)(hs[i] >> 8);
        out[i*4+3] = (uint8_t)(hs[i]);
    }
}

static void jav_b64_encode(const uint8_t *in, size_t len, char *out) {
    static const char tbl[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t j = 0;
    for (size_t i = 0; i < len; i += 3) {
        uint32_t v = ((uint32_t)in[i]) << 16;
        if (i + 1 < len) v |= ((uint32_t)in[i + 1]) << 8;
        if (i + 2 < len) v |= (uint32_t)in[i + 2];
        out[j++] = tbl[(v >> 18) & 63];
        out[j++] = tbl[(v >> 12) & 63];
        out[j++] = (i + 1 < len) ? tbl[(v >> 6) & 63] : '=';
        out[j++] = (i + 2 < len) ? tbl[v & 63] : '=';
    }
    out[j] = '\0';
}

static void jav_os_rand_bytes(uint8_t *out, size_t len) {
    int fd = open("/dev/urandom", O_RDONLY);
    if (fd >= 0) {
        size_t got = 0;
        while (got < len) {
            ssize_t r = read(fd, out + got, len - got);
            if (r <= 0) break;
            got += (size_t)r;
        }
        close(fd);
    }
}
#endif

static void ws_compute_accept(const char *client_key, char *out_b64, size_t out_sz) {
    char concat[256];
    snprintf(concat, sizeof(concat), "%s%s", client_key, JAV_WS_GUID);
    unsigned char digest[20];
    char b64[64];
#if JAV_HAS_OPENSSL
    unsigned int dlen = 0;
    EVP_Digest(concat, strlen(concat), digest, &dlen, EVP_sha1(), NULL);
    EVP_EncodeBlock((unsigned char *)b64, digest, (int)dlen);
#else
    jav_sha1((const uint8_t *)concat, strlen(concat), digest);
    jav_b64_encode(digest, 20, b64);
#endif
    snprintf(out_b64, out_sz, "%s", b64);
}

static JavWebSocket *ws_alloc(JavSocket *sock, int is_client) {
    JavWebSocket *ws = (JavWebSocket *)calloc(1, sizeof(JavWebSocket));
    ws->refcount = 1;
    ws->sock = jav_rt_socket_retain(sock);
    ws->is_client = is_client;
    ws->closed = 0;
    ws->max_msg_bytes = JAV_WS_DEFAULT_MAX;
    jav_rt_record_alloc_obj(JAV_TAG_WS);
    return ws;
}

JavWebSocket *jav_rt_ws_retain(JavWebSocket *ws) {
    if (!ws) return NULL;
    if (jav_rc_load(&ws->refcount) <= 0) jav_rt_panic("Use-after-free detected on websocket retain.", "<native>", 0);
    jav_rc_inc(&ws->refcount);
    return ws;
}

void jav_rt_ws_release(JavWebSocket *ws) {
    if (!ws) return;
    if (jav_rc_load(&ws->refcount) <= 0) jav_rt_panic("Double-free detected on websocket release.", "<native>", 0);
    if (jav_rc_dec(&ws->refcount) == 0) {
        if (ws->sock) { jav_rt_net_close(ws->sock); jav_rt_socket_release(ws->sock); ws->sock = NULL; }
        free(ws);
        jav_rt_record_free_obj(JAV_TAG_WS);
    }
}

int64_t jav_rt_ws_set_max_size(JavWebSocket *ws, int64_t max_bytes) {
    if (!ws || max_bytes <= 0) return 0;
    ws->max_msg_bytes = max_bytes;
    return 1;
}

int64_t jav_rt_ws_is_closed(JavWebSocket *ws) {
    return (!ws || ws->closed || !ws->sock || ws->sock->closed) ? 1 : 0;
}

static int ws_write_frame(JavWebSocket *ws, uint8_t opcode, const uint8_t *payload, size_t len, const char *filename, int64_t line) {
    if (jav_rt_ws_is_closed(ws)) {
        jav_rt_panic_typed("NetworkError", "WebSocket is closed.", filename, line);
        return 0;
    }
    if ((int64_t)len > ws->max_msg_bytes) {
        jav_rt_panic_typed("ProtocolError", "WebSocket message exceeds configured size limit.", filename, line);
        return 0;
    }
    uint8_t hdr[14];
    size_t hlen = 0;
    hdr[hlen++] = (uint8_t)(0x80 | (opcode & 0x0f));
    uint8_t mask_bit = ws->is_client ? 0x80 : 0x00;
    if (len < 126) {
        hdr[hlen++] = (uint8_t)(mask_bit | len);
    } else if (len <= 0xffff) {
        hdr[hlen++] = (uint8_t)(mask_bit | 126);
        hdr[hlen++] = (uint8_t)((len >> 8) & 0xff);
        hdr[hlen++] = (uint8_t)(len & 0xff);
    } else {
        hdr[hlen++] = (uint8_t)(mask_bit | 127);
        for (int i = 7; i >= 0; i--) hdr[hlen++] = (uint8_t)(((uint64_t)len >> (i * 8)) & 0xff);
    }
    uint8_t mask[4] = {0, 0, 0, 0};
    if (ws->is_client) {
#if JAV_HAS_OPENSSL
        RAND_bytes(mask, 4);
#else
        jav_os_rand_bytes(mask, 4);
#endif
        memcpy(hdr + hlen, mask, 4);
        hlen += 4;
    }
    if (raw_send_all(ws->sock, hdr, hlen, filename, line) < 0) return 0;
    if (len > 0) {
        if (ws->is_client) {
            uint8_t *masked = (uint8_t *)malloc(len);
            for (size_t i = 0; i < len; i++) masked[i] = payload[i] ^ mask[i & 3];
            int ok = raw_send_all(ws->sock, masked, len, filename, line) >= 0;
            free(masked);
            return ok;
        }
        return raw_send_all(ws->sock, payload, len, filename, line) >= 0;
    }
    return 1;
}

static int parse_ws_url(const char *url, int *is_wss, char *host, size_t hsz, int64_t *port, char *path, size_t psz) {
    if (strncmp(url, "ws://", 5) == 0) { *is_wss = 0; url += 5; *port = 80; }
    else if (strncmp(url, "wss://", 6) == 0) { *is_wss = 1; url += 6; *port = 443; }
    else return 0;
    const char *slash = strchr(url, '/');
    size_t auth_len = slash ? (size_t)(slash - url) : strlen(url);
    if (auth_len == 0 || auth_len >= hsz) return 0;
    char auth[256];
    memcpy(auth, url, auth_len);
    auth[auth_len] = '\0';
    if (strpbrk(auth, "\r\n")) return 0;
    char *colon = strrchr(auth, ':');
    if (colon && auth[0] != '[') {
        *colon = '\0';
        *port = strtoll(colon + 1, NULL, 10);
    }
    snprintf(host, hsz, "%s", auth);
    if (slash) snprintf(path, psz, "%s", slash);
    else snprintf(path, psz, "/");
    return (*port >= 1 && *port <= 65535) && !strpbrk(path, "\r\n");
}

static int read_http_head(JavSocket *s, char *buf, size_t cap, size_t *out_len, const char *filename, int64_t line) {
    size_t len = 0;
    while (len + 1 < cap) {
        ssize_t n = raw_recv_some(s, buf + len, 1, filename, line);
        if (n <= 0) return -1;
        len += (size_t)n;
        buf[len] = '\0';
        if (len >= 4 && memcmp(buf + len - 4, "\r\n\r\n", 4) == 0) {
            *out_len = len;
            return 0;
        }
    }
    return -1;
}

JavWebSocket *jav_rt_ws_connect(JavStr *url, JavStr *ca_file, double timeout_sec, const char *filename, int64_t line) {
    if (!url || url->length == 0) {
        jav_rt_panic_typed("ProtocolError", "WebSocket URL cannot be empty.", filename, line);
        return NULL;
    }
    int is_wss = 0;
    char host[256], path[1024];
    int64_t port = 0;
    if (!parse_ws_url(url->data, &is_wss, host, sizeof(host), &port, path, sizeof(path))) {
        jav_rt_panic_typed("ProtocolError", "Invalid WebSocket URL (expected ws:// or wss://).", filename, line);
        return NULL;
    }
    JavStr *hs = jav_rt_str_from_cstr(host);
    JavSocket *sock = is_wss
        ? jav_rt_net_tls_connect(hs, port, timeout_sec, ca_file, filename, line)
        : jav_rt_net_tcp_connect(hs, port, timeout_sec, filename, line);
    jav_rt_str_release(hs);
    if (!sock) return NULL;

    unsigned char raw_key[16];
    char key_b64[64];
#if JAV_HAS_OPENSSL
    RAND_bytes(raw_key, 16);
    EVP_EncodeBlock((unsigned char *)key_b64, raw_key, 16);
#else
    jav_os_rand_bytes(raw_key, 16);
    jav_b64_encode(raw_key, 16, key_b64);
#endif

    char req[2048];
    int rlen = snprintf(req, sizeof(req),
        "GET %s HTTP/1.1\r\n"
        "Host: %s:%lld\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: %s\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n",
        path, host, (long long)port, key_b64);
    if (raw_send_all(sock, req, (size_t)rlen, filename, line) < 0) {
        jav_rt_socket_release(sock);
        return NULL;
    }
    char resp[4096];
    size_t resp_len = 0;
    if (read_http_head(sock, resp, sizeof(resp), &resp_len, filename, line) < 0) {
        jav_rt_socket_release(sock);
        jav_rt_panic_typed("ProtocolError", "Incomplete WebSocket handshake response.", filename, line);
        return NULL;
    }
    if (!strstr(resp, " 101 ")) {
        jav_rt_socket_release(sock);
        jav_rt_panic_typed("ProtocolError", "WebSocket upgrade rejected (expected HTTP 101).", filename, line);
        return NULL;
    }
    char expected[64];
    ws_compute_accept(key_b64, expected, sizeof(expected));
    if (!strstr(resp, expected)) {
        jav_rt_socket_release(sock);
        jav_rt_panic_typed("ProtocolError", "Invalid Sec-WebSocket-Accept value from server.", filename, line);
        return NULL;
    }
    JavWebSocket *ws = ws_alloc(sock, 1);
    jav_rt_socket_release(sock);
    return ws;
}

JavWebSocket *jav_rt_ws_accept(JavSocket *client, double timeout_sec, const char *filename, int64_t line) {
    if (!client || client->closed) {
        jav_rt_panic_typed("ProtocolError", "ws_accept requires an open client socket.", filename, line);
        return NULL;
    }
    client->timeout_sec = clamp_timeout(timeout_sec);
    char req[4096];
    size_t rlen = 0;
    if (read_http_head(client, req, sizeof(req), &rlen, filename, line) < 0) {
        jav_rt_panic_typed("ProtocolError", "Incomplete WebSocket upgrade request.", filename, line);
        return NULL;
    }
    char *kline = NULL;
    for (char *p = req; p && *p; ) {
        if (strncasecmp(p, "Sec-WebSocket-Key:", 18) == 0) { kline = p + 18; break; }
        p = strstr(p, "\r\n");
        if (p) p += 2;
    }
    if (!kline) {
        jav_rt_panic_typed("ProtocolError", "Missing Sec-WebSocket-Key header.", filename, line);
        return NULL;
    }
    while (*kline == ' ' || *kline == '\t') kline++;
    char key[128];
    size_t ki = 0;
    while (*kline && *kline != '\r' && *kline != '\n' && ki + 1 < sizeof(key)) key[ki++] = *kline++;
    key[ki] = '\0';
    if (ki == 0) {
        jav_rt_panic_typed("ProtocolError", "Empty Sec-WebSocket-Key header.", filename, line);
        return NULL;
    }
    char accept_b64[64];
    ws_compute_accept(key, accept_b64, sizeof(accept_b64));
    char resp[512];
    int slen = snprintf(resp, sizeof(resp),
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Accept: %s\r\n\r\n", accept_b64);
    if (raw_send_all(client, resp, (size_t)slen, filename, line) < 0) return NULL;
    return ws_alloc(client, 0);
}

int64_t jav_rt_ws_send_text(JavWebSocket *ws, JavStr *msg, const char *filename, int64_t line) {
    return ws_write_frame(ws, 0x1, (const uint8_t *)(msg ? msg->data : ""), msg ? (size_t)msg->length : 0, filename, line);
}

int64_t jav_rt_ws_send_binary(JavWebSocket *ws, JavStr *data, const char *filename, int64_t line) {
    return ws_write_frame(ws, 0x2, (const uint8_t *)(data ? data->data : ""), data ? (size_t)data->length : 0, filename, line);
}

int64_t jav_rt_ws_ping(JavWebSocket *ws, JavStr *payload, const char *filename, int64_t line) {
    size_t len = payload ? (size_t)payload->length : 0;
    if (len > 125) {
        jav_rt_panic_typed("ProtocolError", "WebSocket ping payload exceeds 125 bytes.", filename, line);
        return 0;
    }
    return ws_write_frame(ws, 0x9, (const uint8_t *)(payload ? payload->data : ""), len, filename, line);
}

int64_t jav_rt_ws_pong(JavWebSocket *ws, JavStr *payload, const char *filename, int64_t line) {
    size_t len = payload ? (size_t)payload->length : 0;
    if (len > 125) {
        jav_rt_panic_typed("ProtocolError", "WebSocket pong payload exceeds 125 bytes.", filename, line);
        return 0;
    }
    return ws_write_frame(ws, 0xA, (const uint8_t *)(payload ? payload->data : ""), len, filename, line);
}

int64_t jav_rt_ws_close(JavWebSocket *ws, int64_t code) {
    if (!ws || ws->closed) return 0;
    int64_t cc = (code >= 1000 && code <= 4999) ? code : 1000;
    uint8_t payload[2] = { (uint8_t)((cc >> 8) & 0xff), (uint8_t)(cc & 0xff) };
    jav_rt_try_push();
    ws_write_frame(ws, 0x8, payload, 2, "<ws>", 0);
    jav_rt_exc_clear();
    jav_rt_try_pop();
    ws->closed = 1;
    if (ws->sock) jav_rt_net_close(ws->sock);
    return 1;
}

JavDict *jav_rt_ws_receive(JavWebSocket *ws, const char *filename, int64_t line) {
    JavDict *out = jav_rt_dict_new(4);
    if (jav_rt_ws_is_closed(ws)) {
        jav_rt_panic_typed("NetworkError", "WebSocket is closed.", filename, line);
        return out;
    }
    uint8_t h2[2];
    if (raw_recv_exact(ws->sock, h2, 2, filename, line) < 0) {
        ws->closed = 1;
        if (!jav_rt_exc_has()) jav_rt_panic_typed("ProtocolError", "Unexpected EOF reading WebSocket frame.", filename, line);
        return out;
    }
    if ((h2[0] & 0x70) != 0) {
        jav_rt_panic_typed("ProtocolError", "Invalid WebSocket frame: non-zero RSV bits.", filename, line);
        return out;
    }
    uint8_t opcode = h2[0] & 0x0f;
    if (opcode != 0x1 && opcode != 0x2 && opcode != 0x8 && opcode != 0x9 && opcode != 0xA) {
        jav_rt_panic_typed("ProtocolError", "Invalid WebSocket frame: unsupported opcode.", filename, line);
        return out;
    }
    int masked = (h2[1] & 0x80) != 0;
    if (!ws->is_client && !masked) {
        jav_rt_panic_typed("ProtocolError", "Invalid WebSocket frame: client frames must be masked.", filename, line);
        return out;
    }
    if (ws->is_client && masked) {
        jav_rt_panic_typed("ProtocolError", "Invalid WebSocket frame: server frames must not be masked.", filename, line);
        return out;
    }
    uint64_t plen = h2[1] & 0x7f;
    if (plen == 126) {
        uint8_t ext[2];
        if (raw_recv_exact(ws->sock, ext, 2, filename, line) < 0) return out;
        plen = ((uint64_t)ext[0] << 8) | ext[1];
    } else if (plen == 127) {
        uint8_t ext[8];
        if (raw_recv_exact(ws->sock, ext, 8, filename, line) < 0) return out;
        plen = 0;
        for (int i = 0; i < 8; i++) plen = (plen << 8) | ext[i];
    }
    if ((int64_t)plen > ws->max_msg_bytes) {
        jav_rt_panic_typed("ProtocolError", "WebSocket frame exceeds configured message size limit.", filename, line);
        return out;
    }
    uint8_t mask[4] = {0, 0, 0, 0};
    if (masked && raw_recv_exact(ws->sock, mask, 4, filename, line) < 0) return out;
    uint8_t *payload = NULL;
    if (plen > 0) {
        payload = (uint8_t *)malloc((size_t)plen);
        if (raw_recv_exact(ws->sock, payload, (size_t)plen, filename, line) < 0) {
            free(payload);
            return out;
        }
        if (masked) {
            for (uint64_t i = 0; i < plen; i++) payload[i] ^= mask[i & 3];
        }
    }

    const char *kind = "binary";
    int64_t close_code = 0;
    if (opcode == 0x1) kind = "text";
    else if (opcode == 0x2) kind = "binary";
    else if (opcode == 0x9) kind = "ping";
    else if (opcode == 0xA) kind = "pong";
    else if (opcode == 0x8) {
        kind = "close";
        if (plen >= 2) close_code = ((int64_t)payload[0] << 8) | payload[1];
        ws->closed = 1;
    }
    JavStr *kt = jav_rt_str_from_cstr("type");
    JavStr *vt = jav_rt_str_from_cstr(kind);
    JavStr *kd = jav_rt_str_from_cstr("data");
    JavStr *vd = (payload && plen > 0 && opcode != 0x8)
        ? jav_rt_str_from_len((const char *)payload, (int64_t)plen)
        : jav_rt_str_from_cstr("");
    JavStr *kc = jav_rt_str_from_cstr("code");
    jav_rt_dict_set(out, (int64_t)(uintptr_t)kt, JAV_TAG_STR, (int64_t)(uintptr_t)vt, JAV_TAG_STR, filename, line);
    jav_rt_dict_set(out, (int64_t)(uintptr_t)kd, JAV_TAG_STR, (int64_t)(uintptr_t)vd, JAV_TAG_STR, filename, line);
    jav_rt_dict_set(out, (int64_t)(uintptr_t)kc, JAV_TAG_STR, close_code, JAV_TAG_I64, filename, line);
    jav_rt_str_release(kt); jav_rt_str_release(vt);
    jav_rt_str_release(kd); jav_rt_str_release(vd);
    jav_rt_str_release(kc);
    free(payload);
    return out;
}
