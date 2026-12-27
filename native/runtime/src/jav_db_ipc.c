#define _XOPEN_SOURCE 700
#define _DEFAULT_SOURCE
#include "jav_rt.h"

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

/*
 * JAV v1.3.0 Native Database Abstraction (SQLite3 via dlopen + PostgreSQL probe stub)
 * and Native IPC (Unix Domain Sockets, POSIX Pipes, Bounded POSIX Shared Memory).
 * ABI v8 — Zero Python dependencies.
 */

/* Internal helpers exported by jav_net_v13.c */
extern JavSocket *jav_rt_socket_wrap_fd(int fd, int is_server, int is_unix, const char *unix_path);

/* ---------- SQLite3 Dynamic ABI (libsqlite3.so.0 — zero sqlite3.h dependency) ---------- */

#define JAV_SQLITE_OK      0
#define JAV_SQLITE_ROW     100
#define JAV_SQLITE_DONE    101
#define JAV_SQLITE_INTEGER 1
#define JAV_SQLITE_FLOAT   2
#define JAV_SQLITE_TEXT    3
#define JAV_SQLITE_BLOB    4
#define JAV_SQLITE_NULL    5
#define JAV_SQLITE_TRANSIENT ((void (*)(void *))-1)

typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;

typedef struct SqliteAPI {
    int loaded;
    void *handle;
    int (*open)(const char *, sqlite3 **);
    int (*close)(sqlite3 *);
    const char *(*errmsg)(sqlite3 *);
    int (*busy_timeout)(sqlite3 *, int);
    int (*exec)(sqlite3 *, const char *, int (*)(void *, int, char **, char **), void *, char **);
    void (*free_mem)(void *);
    int (*prepare_v2)(sqlite3 *, const char *, int, sqlite3_stmt **, const char **);
    int (*finalize)(sqlite3_stmt *);
    int (*reset)(sqlite3_stmt *);
    int (*step)(sqlite3_stmt *);
    int (*column_count)(sqlite3_stmt *);
    const char *(*column_name)(sqlite3_stmt *, int);
    int (*column_type)(sqlite3_stmt *, int);
    int64_t (*column_int64)(sqlite3_stmt *, int);
    double (*column_double)(sqlite3_stmt *, int);
    const unsigned char *(*column_text)(sqlite3_stmt *, int);
    const void *(*column_blob)(sqlite3_stmt *, int);
    int (*column_bytes)(sqlite3_stmt *, int);
    int (*bind_int64)(sqlite3_stmt *, int, int64_t);
    int (*bind_double)(sqlite3_stmt *, int, double);
    int (*bind_text)(sqlite3_stmt *, int, const char *, int, void (*)(void *));
    int (*bind_blob)(sqlite3_stmt *, int, const void *, int, void (*)(void *));
    int (*bind_null)(sqlite3_stmt *, int);
} SqliteAPI;

static SqliteAPI g_sq = {0};

static int ensure_sqlite_loaded(const char *filename, int64_t line) {
    if (g_sq.loaded) return 1;
#ifdef __ANDROID__
    void *h = dlopen("libsqlite3.so", RTLD_LAZY);
    if (!h) {
        jav_rt_panic_typed(
            "DatabaseError",
            "Bundled Android SQLite library (libsqlite3.so) not found (set JAV_ANDROID_SQLITE_DIR when building APK).",
            filename,
            line);
        return 0;
    }
#else
    void *h = dlopen("libsqlite3.so.0", RTLD_LAZY);
    if (!h) h = dlopen("libsqlite3.so", RTLD_LAZY);
    if (!h) {
        jav_rt_panic_typed("DatabaseError", "Native SQLite library (libsqlite3.so.0) not found on this system.", filename, line);
        return 0;
    }
#endif
#define LOAD_SYM(field, sym) \
    *(void **)(&g_sq.field) = dlsym(h, sym); \
    if (!g_sq.field) { \
        dlclose(h); \
        jav_rt_panic_typed("DatabaseError", "Missing SQLite symbol: " sym, filename, line); \
        return 0; \
    }
    LOAD_SYM(open, "sqlite3_open");
    LOAD_SYM(close, "sqlite3_close");
    LOAD_SYM(errmsg, "sqlite3_errmsg");
    LOAD_SYM(busy_timeout, "sqlite3_busy_timeout");
    LOAD_SYM(exec, "sqlite3_exec");
    LOAD_SYM(free_mem, "sqlite3_free");
    LOAD_SYM(prepare_v2, "sqlite3_prepare_v2");
    LOAD_SYM(finalize, "sqlite3_finalize");
    LOAD_SYM(reset, "sqlite3_reset");
    LOAD_SYM(step, "sqlite3_step");
    LOAD_SYM(column_count, "sqlite3_column_count");
    LOAD_SYM(column_name, "sqlite3_column_name");
    LOAD_SYM(column_type, "sqlite3_column_type");
    LOAD_SYM(column_int64, "sqlite3_column_int64");
    LOAD_SYM(column_double, "sqlite3_column_double");
    LOAD_SYM(column_text, "sqlite3_column_text");
    LOAD_SYM(column_blob, "sqlite3_column_blob");
    LOAD_SYM(column_bytes, "sqlite3_column_bytes");
    LOAD_SYM(bind_int64, "sqlite3_bind_int64");
    LOAD_SYM(bind_double, "sqlite3_bind_double");
    LOAD_SYM(bind_text, "sqlite3_bind_text");
    LOAD_SYM(bind_blob, "sqlite3_bind_blob");
    LOAD_SYM(bind_null, "sqlite3_bind_null");
#undef LOAD_SYM
    g_sq.handle = h;
    g_sq.loaded = 1;
    return 1;
}

struct JavDB {
    int64_t refcount;
    sqlite3 *conn;
    pthread_t owner_tid;
    int closed;
};

struct JavDBStmt {
    int64_t refcount;
    JavDB *db;
    sqlite3_stmt *stmt;
    int finalized;
};

static int check_db_open(JavDB *db, const char *filename, int64_t line) {
    if (!db || db->closed || !db->conn) {
        jav_rt_panic_typed("DatabaseError", "Database connection is closed.", filename, line);
        return 0;
    }
    if (!pthread_equal(db->owner_tid, pthread_self())) {
        jav_rt_panic_typed("DatabaseError", "Database connection cannot be used from a different OS thread.", filename, line);
        return 0;
    }
    return 1;
}

static int check_stmt_open(JavDBStmt *st, const char *filename, int64_t line) {
    if (!st || st->finalized || !st->stmt) {
        jav_rt_panic_typed("DatabaseError", "Prepared statement is already finalized.", filename, line);
        return 0;
    }
    return check_db_open(st->db, filename, line);
}

JavDB *jav_rt_db_retain(JavDB *db) {
    if (!db) return NULL;
    if (jav_rc_load(&db->refcount) <= 0) jav_rt_panic("Use-after-free detected on database retain.", "<native>", 0);
    jav_rc_inc(&db->refcount);
    return db;
}

int64_t jav_rt_db_close(JavDB *db) {
    if (!db || db->closed) return 0;
    db->closed = 1;
    if (db->conn && g_sq.loaded) {
        g_sq.close(db->conn);
        db->conn = NULL;
    }
    return 1;
}

void jav_rt_db_release(JavDB *db) {
    if (!db) return;
    if (jav_rc_load(&db->refcount) <= 0) jav_rt_panic("Double-free detected on database release.", "<native>", 0);
    if (jav_rc_dec(&db->refcount) == 0) {
        jav_rt_db_close(db);
        free(db);
        jav_rt_record_free_obj(JAV_TAG_DB);
    }
}

int64_t jav_rt_db_is_closed(JavDB *db) {
    return (!db || db->closed || !db->conn) ? 1 : 0;
}

JavDBStmt *jav_rt_db_stmt_retain(JavDBStmt *st) {
    if (!st) return NULL;
    if (jav_rc_load(&st->refcount) <= 0) jav_rt_panic("Use-after-free detected on db_statement retain.", "<native>", 0);
    jav_rc_inc(&st->refcount);
    return st;
}

int64_t jav_rt_stmt_finalize(JavDBStmt *st) {
    if (!st || st->finalized) return 0;
    st->finalized = 1;
    if (st->stmt && g_sq.loaded) {
        g_sq.finalize(st->stmt);
        st->stmt = NULL;
    }
    return 1;
}

void jav_rt_db_stmt_release(JavDBStmt *st) {
    if (!st) return;
    if (jav_rc_load(&st->refcount) <= 0) jav_rt_panic("Double-free detected on db_statement release.", "<native>", 0);
    if (jav_rc_dec(&st->refcount) == 0) {
        jav_rt_stmt_finalize(st);
        if (st->db) { jav_rt_db_release(st->db); st->db = NULL; }
        free(st);
        jav_rt_record_free_obj(JAV_TAG_DB_STMT);
    }
}

JavDB *jav_rt_sqlite_open(JavStr *path, const char *filename, int64_t line) {
    if (!ensure_sqlite_loaded(filename, line)) return NULL;
    const char *p = (path && path->length > 0) ? path->data : ":memory:";
    sqlite3 *conn = NULL;
    int rc = g_sq.open(p, &conn);
    if (rc != JAV_SQLITE_OK) {
        const char *msg = conn ? g_sq.errmsg(conn) : "Failed to open SQLite database.";
        char buf[512];
        snprintf(buf, sizeof(buf), "SQLite open failed: %s", msg);
        if (conn) g_sq.close(conn);
        jav_rt_panic_typed("DatabaseError", buf, filename, line);
        return NULL;
    }
    JavDB *db = (JavDB *)calloc(1, sizeof(JavDB));
    db->refcount = 1;
    db->conn = conn;
    db->owner_tid = pthread_self();
    db->closed = 0;
    jav_rt_record_alloc_obj(JAV_TAG_DB);
    return db;
}

int64_t jav_rt_db_execute(JavDB *db, JavStr *sql, const char *filename, int64_t line) {
    if (!check_db_open(db, filename, line)) return 0;
    char *errmsg = NULL;
    int rc = g_sq.exec(db->conn, sql ? sql->data : "", NULL, NULL, &errmsg);
    if (rc != JAV_SQLITE_OK) {
        char buf[512];
        snprintf(buf, sizeof(buf), "SQLite execute failed: %s", errmsg ? errmsg : g_sq.errmsg(db->conn));
        if (errmsg) g_sq.free_mem(errmsg);
        jav_rt_panic_typed("DatabaseError", buf, filename, line);
        return 0;
    }
    return 1;
}

JavDBStmt *jav_rt_db_prepare(JavDB *db, JavStr *sql, const char *filename, int64_t line) {
    if (!check_db_open(db, filename, line)) return NULL;
    sqlite3_stmt *raw = NULL;
    int rc = g_sq.prepare_v2(db->conn, sql ? sql->data : "", sql ? (int)sql->length : 0, &raw, NULL);
    if (rc != JAV_SQLITE_OK || !raw) {
        char buf[512];
        snprintf(buf, sizeof(buf), "SQLite prepare failed: %s", g_sq.errmsg(db->conn));
        jav_rt_panic_typed("DatabaseError", buf, filename, line);
        return NULL;
    }
    JavDBStmt *st = (JavDBStmt *)calloc(1, sizeof(JavDBStmt));
    st->refcount = 1;
    st->db = jav_rt_db_retain(db);
    st->stmt = raw;
    st->finalized = 0;
    jav_rt_record_alloc_obj(JAV_TAG_DB_STMT);
    return st;
}

static JavList *collect_stmt_rows(JavDBStmt *st, const char *filename, int64_t line) {
    JavList *rows = jav_rt_list_new(4);
    int ncols = g_sq.column_count(st->stmt);
    for (;;) {
        int rc = g_sq.step(st->stmt);
        if (rc == JAV_SQLITE_DONE) break;
        if (rc != JAV_SQLITE_ROW) {
            char buf[512];
            snprintf(buf, sizeof(buf), "SQLite step failed: %s", g_sq.errmsg(st->db->conn));
            jav_rt_panic_typed("DatabaseError", buf, filename, line);
            return rows;
        }
        JavDict *row = jav_rt_dict_new(ncols > 0 ? ncols : 4);
        for (int i = 0; i < ncols; i++) {
            const char *cname = g_sq.column_name(st->stmt, i);
            JavStr *key = jav_rt_str_from_cstr(cname ? cname : "");
            int ctype = g_sq.column_type(st->stmt, i);
            if (ctype == JAV_SQLITE_INTEGER) {
                jav_rt_dict_set(row, (int64_t)(uintptr_t)key, JAV_TAG_STR, g_sq.column_int64(st->stmt, i), JAV_TAG_I64, filename, line);
            } else if (ctype == JAV_SQLITE_FLOAT) {
                double d = g_sq.column_double(st->stmt, i);
                int64_t bits;
                memcpy(&bits, &d, sizeof(bits));
                jav_rt_dict_set(row, (int64_t)(uintptr_t)key, JAV_TAG_STR, bits, JAV_TAG_F64, filename, line);
            } else if (ctype == JAV_SQLITE_TEXT) {
                const unsigned char *txt = g_sq.column_text(st->stmt, i);
                int nb = g_sq.column_bytes(st->stmt, i);
                JavStr *vs = jav_rt_str_from_len(txt ? (const char *)txt : "", nb);
                jav_rt_dict_set(row, (int64_t)(uintptr_t)key, JAV_TAG_STR, (int64_t)(uintptr_t)vs, JAV_TAG_STR, filename, line);
                jav_rt_str_release(vs);
            } else if (ctype == JAV_SQLITE_BLOB) {
                const void *blob = g_sq.column_blob(st->stmt, i);
                int nb = g_sq.column_bytes(st->stmt, i);
                JavStr *vs = jav_rt_str_from_len(blob ? (const char *)blob : "", nb);
                jav_rt_dict_set(row, (int64_t)(uintptr_t)key, JAV_TAG_STR, (int64_t)(uintptr_t)vs, JAV_TAG_STR, filename, line);
                jav_rt_str_release(vs);
            } else {
                jav_rt_dict_set(row, (int64_t)(uintptr_t)key, JAV_TAG_STR, 0, JAV_TAG_NONE, filename, line);
            }
            jav_rt_str_release(key);
        }
        jav_rt_list_append(rows, (int64_t)(uintptr_t)row, JAV_TAG_DICT);
        jav_rt_dict_release(row);
    }
    return rows;
}

JavList *jav_rt_db_query(JavDB *db, JavStr *sql, const char *filename, int64_t line) {
    JavDBStmt *st = jav_rt_db_prepare(db, sql, filename, line);
    if (!st) return jav_rt_list_new(0);
    JavList *rows = collect_stmt_rows(st, filename, line);
    jav_rt_db_stmt_release(st);
    return rows;
}

int64_t jav_rt_db_begin(JavDB *db, const char *filename, int64_t line) {
    JavStr *s = jav_rt_str_from_cstr("BEGIN TRANSACTION");
    int64_t r = jav_rt_db_execute(db, s, filename, line);
    jav_rt_str_release(s);
    return r;
}

int64_t jav_rt_db_commit(JavDB *db, const char *filename, int64_t line) {
    JavStr *s = jav_rt_str_from_cstr("COMMIT");
    int64_t r = jav_rt_db_execute(db, s, filename, line);
    jav_rt_str_release(s);
    return r;
}

int64_t jav_rt_db_rollback(JavDB *db, const char *filename, int64_t line) {
    JavStr *s = jav_rt_str_from_cstr("ROLLBACK");
    int64_t r = jav_rt_db_execute(db, s, filename, line);
    jav_rt_str_release(s);
    return r;
}

int64_t jav_rt_db_busy_timeout(JavDB *db, int64_t ms, const char *filename, int64_t line) {
    if (!check_db_open(db, filename, line)) return 0;
    return g_sq.busy_timeout(db->conn, ms > 0 ? (int)ms : 0) == JAV_SQLITE_OK ? 1 : 0;
}

int64_t jav_rt_stmt_bind_i64(JavDBStmt *st, int64_t idx, int64_t val, const char *filename, int64_t line) {
    if (!check_stmt_open(st, filename, line)) return 0;
    if (g_sq.bind_int64(st->stmt, (int)idx, val) != JAV_SQLITE_OK) {
        jav_rt_panic_typed("DatabaseError", g_sq.errmsg(st->db->conn), filename, line);
        return 0;
    }
    return 1;
}

int64_t jav_rt_stmt_bind_f64(JavDBStmt *st, int64_t idx, double val, const char *filename, int64_t line) {
    if (!check_stmt_open(st, filename, line)) return 0;
    if (g_sq.bind_double(st->stmt, (int)idx, val) != JAV_SQLITE_OK) {
        jav_rt_panic_typed("DatabaseError", g_sq.errmsg(st->db->conn), filename, line);
        return 0;
    }
    return 1;
}

int64_t jav_rt_stmt_bind_text(JavDBStmt *st, int64_t idx, JavStr *val, const char *filename, int64_t line) {
    if (!check_stmt_open(st, filename, line)) return 0;
    if (g_sq.bind_text(st->stmt, (int)idx, val ? val->data : "", val ? (int)val->length : 0, JAV_SQLITE_TRANSIENT) != JAV_SQLITE_OK) {
        jav_rt_panic_typed("DatabaseError", g_sq.errmsg(st->db->conn), filename, line);
        return 0;
    }
    return 1;
}

int64_t jav_rt_stmt_bind_blob(JavDBStmt *st, int64_t idx, JavStr *val, const char *filename, int64_t line) {
    if (!check_stmt_open(st, filename, line)) return 0;
    if (g_sq.bind_blob(st->stmt, (int)idx, val ? val->data : "", val ? (int)val->length : 0, JAV_SQLITE_TRANSIENT) != JAV_SQLITE_OK) {
        jav_rt_panic_typed("DatabaseError", g_sq.errmsg(st->db->conn), filename, line);
        return 0;
    }
    return 1;
}

int64_t jav_rt_stmt_bind_null(JavDBStmt *st, int64_t idx, const char *filename, int64_t line) {
    if (!check_stmt_open(st, filename, line)) return 0;
    if (g_sq.bind_null(st->stmt, (int)idx) != JAV_SQLITE_OK) {
        jav_rt_panic_typed("DatabaseError", g_sq.errmsg(st->db->conn), filename, line);
        return 0;
    }
    return 1;
}

int64_t jav_rt_stmt_execute(JavDBStmt *st, const char *filename, int64_t line) {
    if (!check_stmt_open(st, filename, line)) return 0;
    int rc = g_sq.step(st->stmt);
    if (rc != JAV_SQLITE_DONE && rc != JAV_SQLITE_ROW) {
        char buf[512];
        snprintf(buf, sizeof(buf), "SQLite statement execution failed: %s", g_sq.errmsg(st->db->conn));
        jav_rt_panic_typed("DatabaseError", buf, filename, line);
        return 0;
    }
    return 1;
}

JavList *jav_rt_stmt_query(JavDBStmt *st, const char *filename, int64_t line) {
    if (!check_stmt_open(st, filename, line)) return jav_rt_list_new(0);
    return collect_stmt_rows(st, filename, line);
}

int64_t jav_rt_stmt_reset(JavDBStmt *st, const char *filename, int64_t line) {
    if (!check_stmt_open(st, filename, line)) return 0;
    return g_sq.reset(st->stmt) == JAV_SQLITE_OK ? 1 : 0;
}

/* ---------- PostgreSQL Interface Stub (honestly deferred) ---------- */

int64_t jav_rt_pg_available(void) {
    void *h = dlopen("libpq.so.5", RTLD_LAZY);
    if (!h) return 0;
    dlclose(h);
    return 1;
}

JavDB *jav_rt_pg_connect(JavStr *dsn, const char *filename, int64_t line) {
    (void)dsn;
    jav_rt_panic_typed(
        "DatabaseError",
        "PostgreSQL live driver is not implemented in JAV v1.3.0 (interface stub only; libpq-fe.h headers and live server deferred).",
        filename,
        line);
    return NULL;
}

/* ---------- IPC: Unix Domain Sockets ---------- */

JavSocket *jav_rt_ipc_unix_server(JavStr *path, const char *filename, int64_t line) {
    if (!path || path->length == 0 || (size_t)path->length >= sizeof(((struct sockaddr_un *)0)->sun_path)) {
        jav_rt_panic_typed("IPCError", "Invalid Unix domain socket path.", filename, line);
        return NULL;
    }
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", path->data);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) {
        jav_rt_panic_typed("IPCError", strerror(errno), filename, line);
        return NULL;
    }
    unlink(path->data);
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0 || listen(fd, 16) < 0) {
        int saved = errno;
        close(fd);
        jav_rt_panic_typed("IPCError", strerror(saved), filename, line);
        return NULL;
    }
    chmod(path->data, 0600);
    return jav_rt_socket_wrap_fd(fd, 1, 1, path->data);
}

JavSocket *jav_rt_ipc_unix_connect(JavStr *path, double timeout_sec, const char *filename, int64_t line) {
    (void)timeout_sec;
    if (!path || path->length == 0 || (size_t)path->length >= sizeof(((struct sockaddr_un *)0)->sun_path)) {
        jav_rt_panic_typed("IPCError", "Invalid Unix domain socket path.", filename, line);
        return NULL;
    }
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", path->data);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) {
        jav_rt_panic_typed("IPCError", strerror(errno), filename, line);
        return NULL;
    }
    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        int saved = errno;
        close(fd);
        jav_rt_panic_typed("IPCError", strerror(saved), filename, line);
        return NULL;
    }
    return jav_rt_socket_wrap_fd(fd, 0, 1, NULL);
}

/* ---------- IPC: POSIX Pipes ---------- */

struct JavIpcPipe {
    int64_t refcount;
    int rfd;
    int wfd;
};

JavIpcPipe *jav_rt_pipe_new(const char *filename, int64_t line) {
    int fds[2];
    if (pipe(fds) < 0) {
        jav_rt_panic_typed("IPCError", strerror(errno), filename, line);
        return NULL;
    }
    fcntl(fds[0], F_SETFD, FD_CLOEXEC);
    fcntl(fds[1], F_SETFD, FD_CLOEXEC);
    JavIpcPipe *p = (JavIpcPipe *)calloc(1, sizeof(JavIpcPipe));
    p->refcount = 1;
    p->rfd = fds[0];
    p->wfd = fds[1];
    jav_rt_record_alloc_obj(JAV_TAG_IPC_PIPE);
    return p;
}

JavIpcPipe *jav_rt_pipe_retain(JavIpcPipe *p) {
    if (!p) return NULL;
    if (jav_rc_load(&p->refcount) <= 0) jav_rt_panic("Use-after-free detected on pipe retain.", "<native>", 0);
    jav_rc_inc(&p->refcount);
    return p;
}

int64_t jav_rt_pipe_close_read(JavIpcPipe *p) {
    if (!p || p->rfd < 0) return 0;
    close(p->rfd);
    p->rfd = -1;
    return 1;
}

int64_t jav_rt_pipe_close_write(JavIpcPipe *p) {
    if (!p || p->wfd < 0) return 0;
    close(p->wfd);
    p->wfd = -1;
    return 1;
}

int64_t jav_rt_pipe_close(JavIpcPipe *p) {
    if (!p) return 0;
    int64_t a = jav_rt_pipe_close_read(p);
    int64_t b = jav_rt_pipe_close_write(p);
    return (a || b) ? 1 : 0;
}

void jav_rt_pipe_release(JavIpcPipe *p) {
    if (!p) return;
    if (jav_rc_load(&p->refcount) <= 0) jav_rt_panic("Double-free detected on pipe release.", "<native>", 0);
    if (jav_rc_dec(&p->refcount) == 0) {
        jav_rt_pipe_close(p);
        free(p);
        jav_rt_record_free_obj(JAV_TAG_IPC_PIPE);
    }
}

int64_t jav_rt_pipe_write(JavIpcPipe *p, JavStr *data, const char *filename, int64_t line) {
    if (!p || p->wfd < 0) {
        jav_rt_panic_typed("IPCError", "Pipe write end is closed.", filename, line);
        return 0;
    }
    if (!data || data->length == 0) return 0;
    size_t sent = 0;
    while (sent < (size_t)data->length) {
        ssize_t n = write(p->wfd, data->data + sent, (size_t)data->length - sent);
        if (n < 0) {
            if (errno == EINTR) continue;
            jav_rt_panic_typed("IPCError", strerror(errno), filename, line);
            return 0;
        }
        sent += (size_t)n;
    }
    return (int64_t)sent;
}

JavStr *jav_rt_pipe_read(JavIpcPipe *p, int64_t max_bytes, const char *filename, int64_t line) {
    if (!p || p->rfd < 0) {
        jav_rt_panic_typed("IPCError", "Pipe read end is closed.", filename, line);
        return jav_rt_str_from_cstr("");
    }
    int64_t want = max_bytes > 0 ? max_bytes : 4096;
    if (want > 16 * 1024 * 1024) want = 16 * 1024 * 1024;
    char *buf = (char *)malloc((size_t)want);
    ssize_t n;
    do {
        n = read(p->rfd, buf, (size_t)want);
    } while (n < 0 && errno == EINTR);
    if (n < 0) {
        free(buf);
        jav_rt_panic_typed("IPCError", strerror(errno), filename, line);
        return jav_rt_str_from_cstr("");
    }
    JavStr *res = n > 0 ? jav_rt_str_from_len(buf, (int64_t)n) : jav_rt_str_from_cstr("");
    free(buf);
    return res;
}

/* ---------- IPC: Bounded POSIX Shared Memory (0600, bounds-checked) ---------- */

#define JAV_SHM_MAX_SIZE (64 * 1024 * 1024)

struct JavShm {
    int64_t refcount;
    int fd;
    void *addr;
    int64_t size;
    int closed;
    char name[256];
};

static int validate_shm_name(const char *name, const char *filename, int64_t line) {
    if (!name || name[0] != '/' || name[1] == '\0' || strlen(name) >= 250 || strchr(name + 1, '/') != NULL) {
        jav_rt_panic_typed("IPCError", "Shared memory name must start with '/' and contain no other slashes.", filename, line);
        return 0;
    }
    return 1;
}

#ifdef __ANDROID__
typedef int (*JavASharedMemCreateFn)(const char *, size_t);

static int android_shm_fd(const char *name, int64_t size, int create) {
    if (create) {
        void *liba = dlopen("libandroid.so", RTLD_LAZY);
        if (liba) {
            JavASharedMemCreateFn fn = (JavASharedMemCreateFn)dlsym(liba, "ASharedMemory_create");
            if (fn) {
                int fd = fn(name, (size_t)size);
                if (fd >= 0) return fd;
            }
        }
    }
    char path[256];
    const char *tmp = getenv("TMPDIR");
    if (!tmp || !tmp[0]) tmp = "/data/local/tmp";
    snprintf(path, sizeof(path), "%s/jav_shm_%s", tmp, (name[0] == '/') ? name + 1 : name);
    int flags = create ? (O_CREAT | O_RDWR) : O_RDWR;
    return open(path, flags, 0600);
}
#endif

static JavShm *shm_open_impl(JavStr *name, int64_t size, int create, const char *filename, int64_t line) {
    if (!name || !validate_shm_name(name->data, filename, line)) return NULL;
    if (size <= 0 || size > JAV_SHM_MAX_SIZE) {
        jav_rt_panic_typed("IPCError", "Shared memory size must be between 1 and 67108864 bytes.", filename, line);
        return NULL;
    }
#ifdef __ANDROID__
    int fd = android_shm_fd(name->data, size, create);
#else
    int flags = create ? (O_CREAT | O_RDWR) : O_RDWR;
    int fd = shm_open(name->data, flags, 0600);
#endif
    if (fd < 0) {
        jav_rt_panic_typed("IPCError", strerror(errno), filename, line);
        return NULL;
    }
    if (create && ftruncate(fd, (off_t)size) < 0) {
        int saved = errno;
        close(fd);
        jav_rt_panic_typed("IPCError", strerror(saved), filename, line);
        return NULL;
    }
    void *addr = mmap(NULL, (size_t)size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (addr == MAP_FAILED) {
        int saved = errno;
        close(fd);
        jav_rt_panic_typed("IPCError", strerror(saved), filename, line);
        return NULL;
    }
    JavShm *s = (JavShm *)calloc(1, sizeof(JavShm));
    s->refcount = 1;
    s->fd = fd;
    s->addr = addr;
    s->size = size;
    s->closed = 0;
    snprintf(s->name, sizeof(s->name), "%s", name->data);
    jav_rt_record_alloc_obj(JAV_TAG_SHM);
    return s;
}

JavShm *jav_rt_shm_create(JavStr *name, int64_t size, const char *filename, int64_t line) {
    return shm_open_impl(name, size, 1, filename, line);
}

JavShm *jav_rt_shm_open(JavStr *name, int64_t size, const char *filename, int64_t line) {
    return shm_open_impl(name, size, 0, filename, line);
}

JavShm *jav_rt_shm_retain(JavShm *s) {
    if (!s) return NULL;
    if (jav_rc_load(&s->refcount) <= 0) jav_rt_panic("Use-after-free detected on shm retain.", "<native>", 0);
    jav_rc_inc(&s->refcount);
    return s;
}

int64_t jav_rt_shm_close(JavShm *s) {
    if (!s || s->closed) return 0;
    s->closed = 1;
    if (s->addr && s->addr != MAP_FAILED) {
        munmap(s->addr, (size_t)s->size);
        s->addr = NULL;
    }
    if (s->fd >= 0) {
        close(s->fd);
        s->fd = -1;
    }
    return 1;
}

void jav_rt_shm_release(JavShm *s) {
    if (!s) return;
    if (jav_rc_load(&s->refcount) <= 0) jav_rt_panic("Double-free detected on shm release.", "<native>", 0);
    if (jav_rc_dec(&s->refcount) == 0) {
        jav_rt_shm_close(s);
        free(s);
        jav_rt_record_free_obj(JAV_TAG_SHM);
    }
}

int64_t jav_rt_shm_size(JavShm *s) {
    return (!s || s->closed) ? 0 : s->size;
}

int64_t jav_rt_shm_write_i64(JavShm *s, int64_t offset, int64_t val, const char *filename, int64_t line) {
    if (!s || s->closed || !s->addr) { jav_rt_panic_typed("IPCError", "Shared memory segment is closed.", filename, line); return 0; }
    if (offset < 0 || offset > s->size - (int64_t)sizeof(int64_t)) {
        jav_rt_panic_typed("IPCError", "Shared memory write_i64 out of bounds.", filename, line);
        return 0;
    }
    memcpy((uint8_t *)s->addr + offset, &val, sizeof(int64_t));
    return 1;
}

int64_t jav_rt_shm_read_i64(JavShm *s, int64_t offset, const char *filename, int64_t line) {
    if (!s || s->closed || !s->addr) { jav_rt_panic_typed("IPCError", "Shared memory segment is closed.", filename, line); return 0; }
    if (offset < 0 || offset > s->size - (int64_t)sizeof(int64_t)) {
        jav_rt_panic_typed("IPCError", "Shared memory read_i64 out of bounds.", filename, line);
        return 0;
    }
    int64_t val = 0;
    memcpy(&val, (const uint8_t *)s->addr + offset, sizeof(int64_t));
    return val;
}

int64_t jav_rt_shm_write_text(JavShm *s, int64_t offset, JavStr *text, const char *filename, int64_t line) {
    if (!s || s->closed || !s->addr) { jav_rt_panic_typed("IPCError", "Shared memory segment is closed.", filename, line); return 0; }
    int64_t len = text ? text->length : 0;
    if (offset < 0 || len < 0 || offset > s->size - len) {
        jav_rt_panic_typed("IPCError", "Shared memory write_text out of bounds.", filename, line);
        return 0;
    }
    if (len > 0) memcpy((uint8_t *)s->addr + offset, text->data, (size_t)len);
    return len;
}

JavStr *jav_rt_shm_read_text(JavShm *s, int64_t offset, int64_t max_len, const char *filename, int64_t line) {
    if (!s || s->closed || !s->addr) { jav_rt_panic_typed("IPCError", "Shared memory segment is closed.", filename, line); return jav_rt_str_from_cstr(""); }
    if (offset < 0 || max_len < 0 || offset > s->size - max_len) {
        jav_rt_panic_typed("IPCError", "Shared memory read_text out of bounds.", filename, line);
        return jav_rt_str_from_cstr("");
    }
    return jav_rt_str_from_len((const char *)s->addr + offset, max_len);
}

int64_t jav_rt_shm_unlink(JavStr *name, const char *filename, int64_t line) {
    if (!name || !validate_shm_name(name->data, filename, line)) return 0;
#ifdef __ANDROID__
    char path[256];
    const char *tmp = getenv("TMPDIR");
    if (!tmp || !tmp[0]) tmp = "/data/local/tmp";
    snprintf(path, sizeof(path), "%s/jav_shm_%s", tmp, (name->data[0] == '/') ? name->data + 1 : name->data);
    return unlink(path) == 0 ? 1 : 0;
#else
    return shm_unlink(name->data) == 0 ? 1 : 0;
#endif
}
