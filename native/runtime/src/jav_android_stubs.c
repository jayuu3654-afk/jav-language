#include "jav_rt.h"

/*
 * Android Bionic compatibility shims for optional desktop-only runtime modules
 * (OpenSSL-dependent HTTP/TLS/WS and POSIX shm_open/SQLite not yet cross-built
 * into libjav_app.so in JAV v1.6.0).
 *
 * Never silently succeeds: returns NULL/0 and raises a clear runtime error if called.
 */

#ifdef __ANDROID__

JavSocket *jav_rt_socket_retain(JavSocket *s) { return s; }
void jav_rt_socket_release(JavSocket *s) { (void)s; }
JavWebSocket *jav_rt_ws_retain(JavWebSocket *ws) { return ws; }
void jav_rt_ws_release(JavWebSocket *ws) { (void)ws; }
JavDB *jav_rt_db_retain(JavDB *db) { return db; }
void jav_rt_db_release(JavDB *db) { (void)db; }
JavDBStmt *jav_rt_db_stmt_retain(JavDBStmt *st) { return st; }
void jav_rt_db_stmt_release(JavDBStmt *st) { (void)st; }
JavIpcPipe *jav_rt_pipe_retain(JavIpcPipe *p) { return p; }
void jav_rt_pipe_release(JavIpcPipe *p) { (void)p; }
JavShm *jav_rt_shm_retain(JavShm *s) { return s; }
void jav_rt_shm_release(JavShm *s) { (void)s; }

JavDict *jav_rt_http_get(JavStr *u, JavDict *h, double t, const char *f, int64_t l) {
    (void)u; (void)h; (void)t;
    jav_rt_panic_typed("PlatformError", "HTTP/TLS requires OpenSSL cross-built for Android (deferred in v1.6.0).", f, l);
    return jav_rt_dict_new(0);
}
JavDict *jav_rt_http_post(JavStr *u, JavStr *b, JavDict *h, double t, const char *f, int64_t l) {
    (void)u; (void)b; (void)h; (void)t;
    jav_rt_panic_typed("PlatformError", "HTTP/TLS requires OpenSSL cross-built for Android (deferred in v1.6.0).", f, l);
    return jav_rt_dict_new(0);
}
JavDict *jav_rt_http_post_json(JavStr *u, int64_t bits, int64_t tag, JavDict *h, double t, const char *f, int64_t l) {
    (void)u; (void)bits; (void)tag; (void)h; (void)t;
    jav_rt_panic_typed("PlatformError", "HTTP/TLS requires OpenSSL cross-built for Android (deferred in v1.6.0).", f, l);
    return jav_rt_dict_new(0);
}
JavTask *jav_rt_http_get_async(JavStr *u, JavDict *h, double t, const char *f, int64_t l) {
    (void)u; (void)h; (void)t;
    jav_rt_panic_typed("PlatformError", "Async HTTP/TLS requires OpenSSL cross-built for Android (deferred in v1.6.0).", f, l);
    return jav_rt_task_new(NULL, NULL, NULL);
}
JavTask *jav_rt_http_post_async(JavStr *u, JavStr *b, JavDict *h, double t, const char *f, int64_t l) {
    (void)u; (void)b; (void)h; (void)t;
    jav_rt_panic_typed("PlatformError", "Async HTTP/TLS requires OpenSSL cross-built for Android (deferred in v1.6.0).", f, l);
    return jav_rt_task_new(NULL, NULL, NULL);
}

#endif
