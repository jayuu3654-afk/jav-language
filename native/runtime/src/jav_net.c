#define _XOPEN_SOURCE 700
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
#include <openssl/ssl.h>
#endif
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

/*
 * Native HTTP/1.1 & HTTPS Client (POSIX nonblocking sockets + OpenSSL 3 TLS).
 * Zero Python dependencies.
 *
 * Security controls:
 * - Only allows http:// and https:// schemes.
 * - Rejects CR/LF/NUL in URLs and headers (CRLF injection prevention).
 * - Resolves DNS via getaddrinfo() and blocks loopback, private, link-local,
 *   unspecified, multicast, and IPv4-mapped IPv6 addresses by default.
 * - Connects directly to the validated sockaddr (prevents DNS rebinding TOC/TOU).
 * - Revalidates destination IP after every redirect (max 5 redirects).
 * - Enforces configurable timeout (default 10s, max 120s) and 10 MB body limit.
 * - Explicit opt-in JAV_HTTP_ALLOW_LOCALHOST=1 allows loopback for local tests.
 */

#define JAV_HTTP_MAX_TIMEOUT   120.0
#define JAV_HTTP_MAX_BODY      (10 * 1024 * 1024)
#define JAV_HTTP_MAX_REDIRECTS 5

static int64_t net_now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000LL + (int64_t)(ts.tv_nsec / 1000000LL);
}

static int allow_localhost(void) {
    const char *env = getenv("JAV_HTTP_ALLOW_LOCALHOST");
    return env && env[0] == '1';
}

static int has_bad_ctrl(const char *s, int64_t len) {
    for (int64_t i = 0; i < len; i++) {
        if (s[i] == '\r' || s[i] == '\n' || s[i] == '\0') return 1;
    }
    return 0;
}

static int is_blocked_ipv4(uint32_t host_ip, int allow_loop) {
    uint8_t b0 = (uint8_t)(host_ip >> 24);
    uint8_t b1 = (uint8_t)(host_ip >> 16);
    if (b0 == 0) return 1;                          /* 0.0.0.0/8 */
    if (b0 == 127) return !allow_loop;              /* 127.0.0.0/8 loopback */
    if (b0 == 10) return 1;                         /* 10.0.0.0/8 private */
    if (b0 == 172 && b1 >= 16 && b1 <= 31) return 1;/* 172.16.0.0/12 private */
    if (b0 == 192 && b1 == 168) return 1;           /* 192.168.0.0/16 private */
    if (b0 == 169 && b1 == 254) return 1;           /* 169.254.0.0/16 link-local */
    if (b0 == 100 && b1 >= 64 && b1 <= 127) return 1;/* 100.64.0.0/10 CGNAT */
    if (b0 >= 224) return 1;                        /* multicast / reserved */
    return 0;
}

static int is_blocked_sockaddr(const struct sockaddr *sa, int allow_loop) {
    if (sa->sa_family == AF_INET) {
        const struct sockaddr_in *s4 = (const struct sockaddr_in *)sa;
        return is_blocked_ipv4(ntohl(s4->sin_addr.s_addr), allow_loop);
    }
    if (sa->sa_family == AF_INET6) {
        const struct sockaddr_in6 *s6 = (const struct sockaddr_in6 *)sa;
        const uint8_t *a = s6->sin6_addr.s6_addr;
        /* :: unspecified */
        int all_zero = 1;
        for (int i = 0; i < 16; i++) if (a[i] != 0) all_zero = 0;
        if (all_zero) return 1;
        /* ::1 loopback */
        int is_lo = 1;
        for (int i = 0; i < 15; i++) if (a[i] != 0) is_lo = 0;
        if (is_lo && a[15] == 1) return !allow_loop;
        /* ::ffff:a.b.c.d IPv4-mapped IPv6 */
        int is_v4map = 1;
        for (int i = 0; i < 10; i++) if (a[i] != 0) is_v4map = 0;
        if (is_v4map && a[10] == 0xff && a[11] == 0xff) {
            uint32_t ip4 = ((uint32_t)a[12] << 24) | ((uint32_t)a[13] << 16) |
                           ((uint32_t)a[14] << 8) | (uint32_t)a[15];
            return is_blocked_ipv4(ip4, allow_loop);
        }
        /* fc00::/7 unique local, fe80::/10 link-local, ff00::/8 multicast */
        if ((a[0] & 0xfe) == 0xfc) return 1;
        if (a[0] == 0xfe && (a[1] & 0xc0) == 0x80) return 1;
        if (a[0] == 0xff) return 1;
        return 0;
    }
    return 1;
}

typedef struct ParsedURL {
    int is_https;
    char host[256];
    char port[16];
    char path[2048];
    char full[2400];
} ParsedURL;

static int parse_url(const char *raw, ParsedURL *out, char *err_type, size_t et_sz, char *err_msg, size_t em_sz) {
    if (!raw || raw[0] == '\0') {
        snprintf(err_type, et_sz, "NetworkError");
        snprintf(err_msg, em_sz, "URL cannot be empty.");
        return 0;
    }
    size_t rlen = strlen(raw);
    if (has_bad_ctrl(raw, (int64_t)rlen)) {
        snprintf(err_type, et_sz, "SecurityError");
        snprintf(err_msg, em_sz, "URL contains invalid control characters.");
        return 0;
    }
    memset(out, 0, sizeof(*out));
    snprintf(out->full, sizeof(out->full), "%s", raw);

    const char *rest = NULL;
    if (strncasecmp(raw, "http://", 7) == 0) {
        out->is_https = 0;
        snprintf(out->port, sizeof(out->port), "80");
        rest = raw + 7;
    } else if (strncasecmp(raw, "https://", 8) == 0) {
        out->is_https = 1;
        snprintf(out->port, sizeof(out->port), "443");
        rest = raw + 8;
    } else {
        snprintf(err_type, et_sz, "SecurityError");
        snprintf(err_msg, em_sz, "Blocked URL scheme: only http:// and https:// are allowed.");
        return 0;
    }

    const char *slash = strchr(rest, '/');
    const char *host_end = slash ? slash : rest + strlen(rest);
    if (host_end == rest) {
        snprintf(err_type, et_sz, "NetworkError");
        snprintf(err_msg, em_sz, "Invalid URL: missing host name.");
        return 0;
    }
    const char *colon = NULL;
    for (const char *p = rest; p < host_end; p++) {
        if (*p == ':') colon = p;
    }
    if (colon) {
        size_t hlen = (size_t)(colon - rest);
        size_t plen = (size_t)(host_end - colon - 1);
        if (hlen == 0 || hlen >= sizeof(out->host) || plen == 0 || plen >= sizeof(out->port)) {
            snprintf(err_type, et_sz, "NetworkError");
            snprintf(err_msg, em_sz, "Invalid host or port in URL.");
            return 0;
        }
        memcpy(out->host, rest, hlen);
        out->host[hlen] = '\0';
        memcpy(out->port, colon + 1, plen);
        out->port[plen] = '\0';
    } else {
        size_t hlen = (size_t)(host_end - rest);
        if (hlen >= sizeof(out->host)) {
            snprintf(err_type, et_sz, "NetworkError");
            snprintf(err_msg, em_sz, "Host name too long.");
            return 0;
        }
        memcpy(out->host, rest, hlen);
        out->host[hlen] = '\0';
    }
    if (slash) snprintf(out->path, sizeof(out->path), "%s", slash);
    else snprintf(out->path, sizeof(out->path), "/");
    return 1;
}

/* Async HTTP state machine */
#define HSTATE_INIT      0
#define HSTATE_CONNECT   1
#define HSTATE_TLS       2
#define HSTATE_SEND      3
#define HSTATE_RECV      4

typedef struct HttpCtx {
    char method[16];
    char cur_url[2400];
    ParsedURL parsed;
    char *req_buf;
    size_t req_len;
    size_t req_sent;
    char *resp_buf;
    size_t resp_len;
    size_t resp_cap;
    char *body;
    size_t body_len;
    JavDict *req_headers;
    int fd;
#if JAV_HAS_OPENSSL
    SSL_CTX *ssl_ctx;
    SSL *ssl;
#endif
    int state;
    int redirects;
    int64_t timeout_ms;
    int64_t deadline_ms;
    char filename[256];
    int64_t line;
} HttpCtx;

static void http_close_conn(HttpCtx *ctx) {
#if JAV_HAS_OPENSSL
    if (ctx->ssl) { SSL_shutdown(ctx->ssl); SSL_free(ctx->ssl); ctx->ssl = NULL; }
    if (ctx->ssl_ctx) { SSL_CTX_free(ctx->ssl_ctx); ctx->ssl_ctx = NULL; }
#endif
    if (ctx->fd >= 0) { close(ctx->fd); ctx->fd = -1; }
}

static void http_ctx_cleanup(void *p) {
    HttpCtx *ctx = (HttpCtx *)p;
    http_close_conn(ctx);
    free(ctx->req_buf);
    free(ctx->resp_buf);
    free(ctx->body);
    if (ctx->req_headers) jav_rt_dict_release(ctx->req_headers);
    free(ctx);
}

static void http_build_request(HttpCtx *ctx) {
    free(ctx->req_buf);
    size_t cap = 4096 + ctx->body_len;
    ctx->req_buf = (char *)malloc(cap);
    size_t len = (size_t)snprintf(
        ctx->req_buf, cap,
        "%s %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: JAV-Native/1.0.0\r\nConnection: close\r\n",
        ctx->method, ctx->parsed.path, ctx->parsed.host);

    if (ctx->req_headers) {
        for (int64_t idx = ctx->req_headers->head; idx >= 0; idx = ctx->req_headers->entries[idx].next) {
            if (ctx->req_headers->entries[idx].state != JAV_ENTRY_OCCUPIED) continue;
            JavStr *k = jav_rt_format_value(ctx->req_headers->entries[idx].key.bits, ctx->req_headers->entries[idx].key.tag, 0);
            JavStr *v = jav_rt_format_value(ctx->req_headers->entries[idx].value.bits, ctx->req_headers->entries[idx].value.tag, 0);
            size_t add = (size_t)k->length + (size_t)v->length + 8;
            if (len + add >= cap) { cap = (cap + add) * 2; ctx->req_buf = (char *)realloc(ctx->req_buf, cap); }
            len += (size_t)snprintf(ctx->req_buf + len, cap - len, "%s: %s\r\n", k->data, v->data);
            jav_rt_str_release(k);
            jav_rt_str_release(v);
        }
    }
    if (ctx->body_len > 0) {
        if (len + ctx->body_len + 64 >= cap) { cap = len + ctx->body_len + 128; ctx->req_buf = (char *)realloc(ctx->req_buf, cap); }
        len += (size_t)snprintf(ctx->req_buf + len, cap - len, "Content-Length: %zu\r\n\r\n", ctx->body_len);
        memcpy(ctx->req_buf + len, ctx->body, ctx->body_len);
        len += ctx->body_len;
    } else {
        len += (size_t)snprintf(ctx->req_buf + len, cap - len, "\r\n");
    }
    ctx->req_len = len;
    ctx->req_sent = 0;
}

/* Strict HTTP/1.1 Transfer-Encoding: chunked decoder.
 * Returns 1 on success (decoded body written to *out_buf / *out_len),
 * 0 if incomplete, -1 if malformed or exceeds JAV_HTTP_MAX_BODY. */
static int decode_chunked_body(const char *src, size_t src_len, char **out_buf, size_t *out_len) {
    size_t pos = 0;
    size_t cap = src_len < 64 ? 64 : src_len;
    size_t len = 0;
    char *dst = (char *)malloc(cap + 1);
    if (!dst) return -1;

    while (1) {
        if (pos >= src_len) { free(dst); return 0; }
        const char *line_start = src + pos;
        const char *crlf = NULL;
        for (size_t i = pos; i + 1 < src_len; i++) {
            if (src[i] == '\r' && src[i + 1] == '\n') { crlf = src + i; break; }
        }
        if (!crlf) { free(dst); return 0; }

        /* Parse hexadecimal chunk size (stopping before optional ';extension' or spaces) */
        const char *p = line_start;
        if (p == crlf || !isxdigit((unsigned char)*p)) { free(dst); return -1; }
        size_t chunk_sz = 0;
        while (p < crlf && isxdigit((unsigned char)*p)) {
            int digit = (*p >= '0' && *p <= '9') ? (*p - '0')
                      : (*p >= 'a' && *p <= 'f') ? (*p - 'a' + 10)
                      : (*p - 'A' + 10);
            if (chunk_sz > (JAV_HTTP_MAX_BODY >> 4)) { free(dst); return -1; }
            chunk_sz = (chunk_sz << 4) | (size_t)digit;
            p++;
        }
        while (p < crlf && (*p == ' ' || *p == '\t')) p++;
        if (p < crlf && *p != ';') { free(dst); return -1; }

        pos = (size_t)(crlf - src) + 2;
        if (chunk_sz == 0) {
            /* Consume optional trailer headers up to empty line */
            if (pos + 1 < src_len && src[pos] == '\r' && src[pos + 1] == '\n') {
                dst[len] = '\0';
                *out_buf = dst;
                *out_len = len;
                return 1;
            }
            const char *end_trail = NULL;
            for (size_t i = pos; i + 3 < src_len; i++) {
                if (src[i] == '\r' && src[i + 1] == '\n' && src[i + 2] == '\r' && src[i + 3] == '\n') {
                    end_trail = src + i;
                    break;
                }
            }
            if (!end_trail) { free(dst); return 0; }
            dst[len] = '\0';
            *out_buf = dst;
            *out_len = len;
            return 1;
        }
        if (len + chunk_sz > JAV_HTTP_MAX_BODY) { free(dst); return -1; }
        if (pos + chunk_sz + 2 > src_len) { free(dst); return 0; }
        if (src[pos + chunk_sz] != '\r' || src[pos + chunk_sz + 1] != '\n') { free(dst); return -1; }

        if (len + chunk_sz + 1 > cap) {
            while (len + chunk_sz + 1 > cap) cap *= 2;
            char *nd = (char *)realloc(dst, cap + 1);
            if (!nd) { free(dst); return -1; }
            dst = nd;
        }
        memcpy(dst + len, src + pos, chunk_sz);
        len += chunk_sz;
        pos += chunk_sz + 2;
    }
}

static int value_contains_ci(const char *s, size_t slen, const char *needle) {
    size_t nlen = strlen(needle);
    if (nlen == 0 || nlen > slen) return 0;
    for (size_t i = 0; i + nlen <= slen; i++) {
        if (strncasecmp(s + i, needle, nlen) == 0) return 1;
    }
    return 0;
}

static void resolve_redirect_url(const ParsedURL *base, const char *loc, char *out, size_t out_sz) {
    if (strncasecmp(loc, "http://", 7) == 0 || strncasecmp(loc, "https://", 8) == 0) {
        snprintf(out, out_sz, "%s", loc);
        return;
    }
    const char *scheme = base->is_https ? "https" : "http";
    int default_port = (base->is_https && strcmp(base->port, "443") == 0) ||
                       (!base->is_https && strcmp(base->port, "80") == 0);
    if (loc[0] == '/') {
        if (default_port) snprintf(out, out_sz, "%s://%s%s", scheme, base->host, loc);
        else snprintf(out, out_sz, "%s://%s:%s%s", scheme, base->host, base->port, loc);
    } else {
        if (default_port) snprintf(out, out_sz, "%s://%s/%s", scheme, base->host, loc);
        else snprintf(out, out_sz, "%s://%s:%s/%s", scheme, base->host, base->port, loc);
    }
}

static JavDict *http_parse_response(HttpCtx *ctx, int *is_redirect, char *redir_url, size_t redir_sz, int *bad_chunk) {
    *is_redirect = 0;
    *bad_chunk = 0;
    redir_url[0] = '\0';
    if (!ctx->resp_buf || ctx->resp_len == 0) return NULL;
    ctx->resp_buf[ctx->resp_len] = '\0';

    char *hdr_end = strstr(ctx->resp_buf, "\r\n\r\n");
    size_t sep_len = 4;
    if (!hdr_end) { hdr_end = strstr(ctx->resp_buf, "\n\n"); sep_len = 2; }
    if (!hdr_end) return NULL;

    int64_t status = 0;
    const char *sp = strchr(ctx->resp_buf, ' ');
    if (sp && sp < hdr_end) status = strtoll(sp + 1, NULL, 10);

    int is_chunked = 0;
    JavDict *headers = jav_rt_dict_new(8);
    char *line = strstr(ctx->resp_buf, "\r\n");
    if (line) line += 2;
    while (line && line < hdr_end) {
        char *eol = strstr(line, "\r\n");
        if (!eol || eol > hdr_end) eol = hdr_end;
        char *col = (char *)memchr(line, ':', (size_t)(eol - line));
        if (col) {
            size_t klen = (size_t)(col - line);
            const char *vs = col + 1;
            while (vs < eol && (*vs == ' ' || *vs == '\t')) vs++;
            size_t vlen = (size_t)(eol - vs);
            JavStr *hk = jav_rt_str_from_len(line, (int64_t)klen);
            JavStr *hv = jav_rt_str_from_len(vs, (int64_t)vlen);
            jav_rt_dict_set(headers, (int64_t)(uintptr_t)hk, JAV_TAG_STR, (int64_t)(uintptr_t)hv, JAV_TAG_STR, ctx->filename, ctx->line);
            if (klen == 17 && strncasecmp(line, "Transfer-Encoding", 17) == 0 &&
                value_contains_ci(vs, vlen, "chunked")) {
                is_chunked = 1;
            }
            if ((status == 301 || status == 302 || status == 303 || status == 307 || status == 308) &&
                klen == 8 && strncasecmp(line, "Location", 8) == 0) {
                char raw_loc[2048];
                snprintf(raw_loc, sizeof(raw_loc), "%.*s", (int)(vlen < sizeof(raw_loc) - 1 ? vlen : sizeof(raw_loc) - 1), vs);
                if (!has_bad_ctrl(raw_loc, (int64_t)strlen(raw_loc))) {
                    *is_redirect = 1;
                    resolve_redirect_url(&ctx->parsed, raw_loc, redir_url, redir_sz);
                }
            }
            jav_rt_str_release(hk);
            jav_rt_str_release(hv);
        }
        line = (eol < hdr_end) ? eol + 2 : NULL;
    }

    if (*is_redirect && redir_url[0] != '\0') {
        jav_rt_dict_release(headers);
        return NULL;
    }

    const char *body_start = hdr_end + sep_len;
    size_t body_len = ctx->resp_len - (size_t)(body_start - ctx->resp_buf);
    JavStr *body_str = NULL;
    if (is_chunked) {
        char *decoded = NULL;
        size_t decoded_len = 0;
        int rc = decode_chunked_body(body_start, body_len, &decoded, &decoded_len);
        if (rc != 1) {
            jav_rt_dict_release(headers);
            *bad_chunk = 1;
            return NULL;
        }
        body_str = jav_rt_str_from_len(decoded, (int64_t)decoded_len);
        free(decoded);
    } else {
        body_str = jav_rt_str_from_len(body_start, (int64_t)body_len);
    }
    JavStr *url_str = jav_rt_str_from_cstr(ctx->cur_url);

    JavDict *resp = jav_rt_dict_new(8);
    JavStr *ks_status = jav_rt_str_from_cstr("status");
    JavStr *ks_ok = jav_rt_str_from_cstr("ok");
    JavStr *ks_body = jav_rt_str_from_cstr("body");
    JavStr *ks_headers = jav_rt_str_from_cstr("headers");
    JavStr *ks_url = jav_rt_str_from_cstr("url");

    jav_rt_dict_set(resp, (int64_t)(uintptr_t)ks_status, JAV_TAG_STR, status, JAV_TAG_I64, ctx->filename, ctx->line);
    jav_rt_dict_set(resp, (int64_t)(uintptr_t)ks_ok, JAV_TAG_STR, (status >= 200 && status < 300) ? 1 : 0, JAV_TAG_BOOL, ctx->filename, ctx->line);
    jav_rt_dict_set(resp, (int64_t)(uintptr_t)ks_body, JAV_TAG_STR, (int64_t)(uintptr_t)body_str, JAV_TAG_STR, ctx->filename, ctx->line);
    jav_rt_dict_set(resp, (int64_t)(uintptr_t)ks_headers, JAV_TAG_STR, (int64_t)(uintptr_t)headers, JAV_TAG_DICT, ctx->filename, ctx->line);
    jav_rt_dict_set(resp, (int64_t)(uintptr_t)ks_url, JAV_TAG_STR, (int64_t)(uintptr_t)url_str, JAV_TAG_STR, ctx->filename, ctx->line);

    jav_rt_str_release(ks_status); jav_rt_str_release(ks_ok);
    jav_rt_str_release(ks_body);   jav_rt_str_release(ks_headers);
    jav_rt_str_release(ks_url);    jav_rt_str_release(body_str);
    jav_rt_str_release(url_str);   jav_rt_dict_release(headers);
    return resp;
}

static int64_t http_step(JavTask *task) {
    HttpCtx *ctx = (HttpCtx *)task->user_ctx;
    if (!ctx || task->cancelled) return 1;
    if (net_now_ms() >= ctx->deadline_ms) {
        jav_rt_task_fail(task, "NetworkError", "HTTP request timed out.");
        return 1;
    }
    task->wake_at_ms = ctx->deadline_ms;

    if (ctx->state == HSTATE_INIT) {
        char et[64], em[256];
        if (!parse_url(ctx->cur_url, &ctx->parsed, et, sizeof(et), em, sizeof(em))) {
            jav_rt_task_fail(task, et, em);
            return 1;
        }
        struct addrinfo hints, *res = NULL;
        memset(&hints, 0, sizeof(hints));
        hints.ai_socktype = SOCK_STREAM;
        hints.ai_family = AF_UNSPEC;
        if (getaddrinfo(ctx->parsed.host, ctx->parsed.port, &hints, &res) != 0 || !res) {
            jav_rt_task_fail(task, "NetworkError", "Could not resolve host name.");
            return 1;
        }
        int allow_lo = allow_localhost();
        struct addrinfo *chosen = NULL;
        for (struct addrinfo *ai = res; ai; ai = ai->ai_next) {
            if (is_blocked_sockaddr(ai->ai_addr, allow_lo)) {
                freeaddrinfo(res);
                jav_rt_task_fail(task, "SecurityError", "Blocked connection to private, loopback, or link-local IP address (SSRF protection).");
                return 1;
            }
            if (!chosen) chosen = ai;
        }
        int fd = socket(chosen->ai_family, chosen->ai_socktype, chosen->ai_protocol);
        if (fd < 0) {
            freeaddrinfo(res);
            jav_rt_task_fail(task, "NetworkError", "Failed to create socket.");
            return 1;
        }
        int flags = fcntl(fd, F_GETFL, 0);
        fcntl(fd, F_SETFL, flags | O_NONBLOCK);
        /* Connect directly to the validated sockaddr (prevents DNS rebinding!) */
        int rc = connect(fd, chosen->ai_addr, chosen->ai_addrlen);
        freeaddrinfo(res);
        if (rc < 0 && errno != EINPROGRESS) {
            close(fd);
            jav_rt_task_fail(task, "NetworkError", "Connection failed.");
            return 1;
        }
        ctx->fd = fd;
        ctx->state = (rc == 0) ? (ctx->parsed.is_https ? HSTATE_TLS : HSTATE_SEND) : HSTATE_CONNECT;
        http_build_request(ctx);
        task->wait_fd = fd;
        task->wait_events = POLLOUT;
        if (rc != 0) return 0;
    }

    if (ctx->state == HSTATE_CONNECT) {
        int so_err = 0;
        socklen_t len = sizeof(so_err);
        if (getsockopt(ctx->fd, SOL_SOCKET, SO_ERROR, &so_err, &len) < 0 || so_err != 0) {
            jav_rt_task_fail(task, "NetworkError", "Connection refused or unreachable.");
            return 1;
        }
        ctx->state = ctx->parsed.is_https ? HSTATE_TLS : HSTATE_SEND;
    }

    if (ctx->state == HSTATE_TLS) {
#if JAV_HAS_OPENSSL
        if (!ctx->ssl_ctx) {
            ctx->ssl_ctx = SSL_CTX_new(TLS_client_method());
            if (!ctx->ssl_ctx) { jav_rt_task_fail(task, "NetworkError", "TLS initialization failed."); return 1; }
            SSL_CTX_set_default_verify_paths(ctx->ssl_ctx);
            SSL_CTX_set_verify(ctx->ssl_ctx, SSL_VERIFY_PEER, NULL);
            ctx->ssl = SSL_new(ctx->ssl_ctx);
            SSL_set_fd(ctx->ssl, ctx->fd);
            SSL_set_tlsext_host_name(ctx->ssl, ctx->parsed.host);
            SSL_set1_host(ctx->ssl, ctx->parsed.host);
        }
        int rc = SSL_connect(ctx->ssl);
        if (rc <= 0) {
            int err = SSL_get_error(ctx->ssl, rc);
            if (err == SSL_ERROR_WANT_READ)  { task->wait_fd = ctx->fd; task->wait_events = POLLIN;  return 0; }
            if (err == SSL_ERROR_WANT_WRITE) { task->wait_fd = ctx->fd; task->wait_events = POLLOUT; return 0; }
            jav_rt_task_fail(task, "NetworkError", "TLS handshake or certificate verification failed.");
            return 1;
        }
        ctx->state = HSTATE_SEND;
#else
        jav_rt_task_fail(task, "TLSError", "HTTPS requires OpenSSL 3 bundled for Android (set JAV_ANDROID_OPENSSL_DIR).");
        return 1;
#endif
    }

    if (ctx->state == HSTATE_SEND) {
        while (ctx->req_sent < ctx->req_len) {
#if JAV_HAS_OPENSSL
            ssize_t n = ctx->ssl
                ? SSL_write(ctx->ssl, ctx->req_buf + ctx->req_sent, (int)(ctx->req_len - ctx->req_sent))
                : send(ctx->fd, ctx->req_buf + ctx->req_sent, ctx->req_len - ctx->req_sent, 0);
            if (n > 0) {
                ctx->req_sent += (size_t)n;
            } else if (ctx->ssl) {
                int err = SSL_get_error(ctx->ssl, (int)n);
                if (err == SSL_ERROR_WANT_READ)  { task->wait_fd = ctx->fd; task->wait_events = POLLIN;  return 0; }
                if (err == SSL_ERROR_WANT_WRITE) { task->wait_fd = ctx->fd; task->wait_events = POLLOUT; return 0; }
                jav_rt_task_fail(task, "NetworkError", "Failed sending HTTPS request.");
                return 1;
            } else {
                if (errno == EAGAIN || errno == EWOULDBLOCK) { task->wait_fd = ctx->fd; task->wait_events = POLLOUT; return 0; }
                jav_rt_task_fail(task, "NetworkError", "Failed sending HTTP request.");
                return 1;
            }
#else
            ssize_t n = send(ctx->fd, ctx->req_buf + ctx->req_sent, ctx->req_len - ctx->req_sent, 0);
            if (n > 0) {
                ctx->req_sent += (size_t)n;
            } else {
                if (errno == EAGAIN || errno == EWOULDBLOCK) { task->wait_fd = ctx->fd; task->wait_events = POLLOUT; return 0; }
                jav_rt_task_fail(task, "NetworkError", "Failed sending HTTP request.");
                return 1;
            }
#endif
        }
        ctx->state = HSTATE_RECV;
        ctx->resp_len = 0;
        if (!ctx->resp_buf) { ctx->resp_cap = 4096; ctx->resp_buf = (char *)malloc(ctx->resp_cap); }
        task->wait_fd = ctx->fd;
        task->wait_events = POLLIN;
        return 0;
    }

    if (ctx->state == HSTATE_RECV) {
        char chunk[4096];
        while (1) {
#if JAV_HAS_OPENSSL
            ssize_t n = ctx->ssl
                ? SSL_read(ctx->ssl, chunk, (int)sizeof(chunk))
                : recv(ctx->fd, chunk, sizeof(chunk), 0);
#else
            ssize_t n = recv(ctx->fd, chunk, sizeof(chunk), 0);
#endif
            if (n > 0) {
                if (ctx->resp_len + (size_t)n > JAV_HTTP_MAX_BODY) {
                    jav_rt_task_fail(task, "NetworkError", "HTTP response exceeds maximum allowed size (10 MB).");
                    return 1;
                }
                while (ctx->resp_len + (size_t)n + 1 >= ctx->resp_cap) {
                    ctx->resp_cap *= 2;
                    ctx->resp_buf = (char *)realloc(ctx->resp_buf, ctx->resp_cap);
                }
                memcpy(ctx->resp_buf + ctx->resp_len, chunk, (size_t)n);
                ctx->resp_len += (size_t)n;
            } else if (n == 0) {
                break; /* EOF: response complete */
#if JAV_HAS_OPENSSL
            } else if (ctx->ssl) {
                int err = SSL_get_error(ctx->ssl, (int)n);
                if (err == SSL_ERROR_WANT_READ)  { task->wait_fd = ctx->fd; task->wait_events = POLLIN;  return 0; }
                if (err == SSL_ERROR_WANT_WRITE) { task->wait_fd = ctx->fd; task->wait_events = POLLOUT; return 0; }
                if (err == SSL_ERROR_ZERO_RETURN) break;
                jav_rt_task_fail(task, "NetworkError", "Error reading HTTPS response.");
                return 1;
#endif
            } else {
                if (errno == EAGAIN || errno == EWOULDBLOCK) { task->wait_fd = ctx->fd; task->wait_events = POLLIN; return 0; }
                jav_rt_task_fail(task, "NetworkError", "Error reading HTTP response.");
                return 1;
            }
        }
        int is_redir = 0;
        int bad_chunk = 0;
        char redir_url[2400];
        JavDict *resp = http_parse_response(ctx, &is_redir, redir_url, sizeof(redir_url), &bad_chunk);
        if (is_redir) {
            if (ctx->redirects >= JAV_HTTP_MAX_REDIRECTS) {
                jav_rt_task_fail(task, "NetworkError", "Too many HTTP redirects (limit is 5).");
                return 1;
            }
            ctx->redirects++;
            http_close_conn(ctx);
            snprintf(ctx->cur_url, sizeof(ctx->cur_url), "%s", redir_url);
            ctx->state = HSTATE_INIT;
            ctx->resp_len = 0;
            task->wait_fd = -1;
            return 0;
        }
        if (bad_chunk) {
            jav_rt_task_fail(task, "NetworkError", "Malformed or truncated chunked HTTP response.");
            return 1;
        }
        if (!resp) {
            jav_rt_task_fail(task, "NetworkError", "Malformed HTTP response.");
            return 1;
        }
        jav_rt_task_complete(task, (int64_t)(uintptr_t)resp, JAV_TAG_DICT);
        jav_rt_dict_release(resp);
        return 1;
    }
    return 1;
}

static int validate_headers_dict(JavDict *headers, const char *filename, int64_t line) {
    if (!headers) return 1;
    for (int64_t idx = headers->head; idx >= 0; idx = headers->entries[idx].next) {
        if (headers->entries[idx].state != JAV_ENTRY_OCCUPIED) continue;
        JavStr *k = jav_rt_format_value(headers->entries[idx].key.bits, headers->entries[idx].key.tag, 0);
        JavStr *v = jav_rt_format_value(headers->entries[idx].value.bits, headers->entries[idx].value.tag, 0);
        int bad = has_bad_ctrl(k->data, k->length) || has_bad_ctrl(v->data, v->length);
        jav_rt_str_release(k);
        jav_rt_str_release(v);
        if (bad) {
            jav_rt_panic_typed("SecurityError", "Invalid control character in HTTP header (CRLF injection blocked).", filename, line);
            return 0;
        }
    }
    return 1;
}

static JavTask *make_http_task(const char *method, JavStr *url, JavStr *body, JavDict *headers, double timeout_sec, const char *filename, int64_t line) {
    if (timeout_sec <= 0.0 || timeout_sec > JAV_HTTP_MAX_TIMEOUT) {
        jav_rt_panic_typed("NetworkError", "HTTP timeout must be between 0 and 120 seconds.", filename, line);
        return NULL;
    }
    if (!validate_headers_dict(headers, filename, line)) return NULL;
    if (!url || url->length == 0) {
        jav_rt_panic_typed("NetworkError", "URL cannot be empty.", filename, line);
        return NULL;
    }
    HttpCtx *ctx = (HttpCtx *)calloc(1, sizeof(HttpCtx));
    snprintf(ctx->method, sizeof(ctx->method), "%s", method);
    snprintf(ctx->cur_url, sizeof(ctx->cur_url), "%s", url->data);
    snprintf(ctx->filename, sizeof(ctx->filename), "%s", filename ? filename : "<native>");
    ctx->line = line;
    ctx->fd = -1;
    ctx->state = HSTATE_INIT;
    ctx->timeout_ms = (int64_t)(timeout_sec * 1000.0);
    ctx->deadline_ms = net_now_ms() + ctx->timeout_ms;
    if (body && body->length > 0) {
        ctx->body = (char *)malloc((size_t)body->length + 1);
        memcpy(ctx->body, body->data, (size_t)body->length);
        ctx->body[body->length] = '\0';
        ctx->body_len = (size_t)body->length;
    }
    if (headers) ctx->req_headers = jav_rt_dict_retain(headers);
    return jav_rt_task_new(http_step, ctx, http_ctx_cleanup);
}

JavTask *jav_rt_http_get_async(JavStr *url, JavDict *headers, double timeout_sec, const char *filename, int64_t line) {
    double t = timeout_sec > 0.0 ? timeout_sec : 10.0;
    JavTask *task = make_http_task("GET", url, NULL, headers, t, filename, line);
    if (task) jav_rt_task_release(jav_rt_task_spawn(task));
    return task;
}

JavTask *jav_rt_http_post_async(JavStr *url, JavStr *body, JavDict *headers, double timeout_sec, const char *filename, int64_t line) {
    double t = timeout_sec > 0.0 ? timeout_sec : 10.0;
    JavTask *task = make_http_task("POST", url, body, headers, t, filename, line);
    if (task) jav_rt_task_release(jav_rt_task_spawn(task));
    return task;
}

JavDict *jav_rt_http_get(JavStr *url, JavDict *headers, double timeout_sec, const char *filename, int64_t line) {
    JavTask *task = jav_rt_http_get_async(url, headers, timeout_sec, filename, line);
    if (!task) return NULL;
    int64_t res = jav_rt_task_await(task, JAV_TAG_DICT, filename, line);
    jav_rt_task_release(task);
    return (JavDict *)(uintptr_t)res;
}

JavDict *jav_rt_http_post(JavStr *url, JavStr *body, JavDict *headers, double timeout_sec, const char *filename, int64_t line) {
    JavTask *task = jav_rt_http_post_async(url, body, headers, timeout_sec, filename, line);
    if (!task) return NULL;
    int64_t res = jav_rt_task_await(task, JAV_TAG_DICT, filename, line);
    jav_rt_task_release(task);
    return (JavDict *)(uintptr_t)res;
}

JavDict *jav_rt_http_post_json(JavStr *url, int64_t bits, int64_t tag, JavDict *headers, double timeout_sec, const char *filename, int64_t line) {
    JavStr *encoded = jav_rt_json_stringify(bits, tag, 0, filename, line);
    if (jav_rt_exc_has()) { jav_rt_str_release(encoded); return NULL; }
    JavDict *hdrs = headers ? jav_rt_dict_retain(headers) : jav_rt_dict_new(4);
    JavStr *ck = jav_rt_str_from_cstr("Content-Type");
    JavStr *cv = jav_rt_str_from_cstr("application/json");
    if (!jav_rt_dict_contains(hdrs, (int64_t)(uintptr_t)ck, JAV_TAG_STR, filename, line)) {
        jav_rt_dict_set(hdrs, (int64_t)(uintptr_t)ck, JAV_TAG_STR, (int64_t)(uintptr_t)cv, JAV_TAG_STR, filename, line);
    }
    JavDict *resp = jav_rt_http_post(url, encoded, hdrs, timeout_sec, filename, line);
    jav_rt_str_release(ck);
    jav_rt_str_release(cv);
    jav_rt_dict_release(hdrs);
    jav_rt_str_release(encoded);
    return resp;
}
