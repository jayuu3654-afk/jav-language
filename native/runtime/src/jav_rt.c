#define _POSIX_C_SOURCE 200809L
#include "jav_rt.h"

#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* ---------- Thread-Safe Runtime Allocation Tracking (Atomics) ---------- */

static int64_t g_live_allocs = 0;
static int64_t g_live_str = 0;
static int64_t g_live_list = 0;
static int64_t g_live_dict = 0;
static int64_t g_live_closure = 0;
static int64_t g_live_cell = 0;
static int64_t g_live_task = 0;
static int64_t g_live_channel = 0;
static int64_t g_live_mutex = 0;
static int64_t g_live_sem = 0;
static int64_t g_live_ptr = 0;
static int64_t g_live_ffi = 0;
static int64_t g_live_thread = 0;
static int64_t g_live_sync = 0;
static int64_t g_live_atomic = 0;
static int64_t g_live_socket = 0;
static int64_t g_live_ws = 0;
static int64_t g_live_db = 0;
static int64_t g_live_ipc = 0;
static int64_t g_live_gui = 0;
static int64_t g_total_allocs = 0;
static int64_t g_total_frees = 0;
static int64_t g_peak_allocs = 0;
static int64_t g_active_workers = 0;
static int64_t g_gc_deferred = 0;

/* ---------- Trial-Deletion Cycle GC State (Mutex-Protected + Worker Deferral) ---------- */

#define GC_STATE_NORMAL 0
#define GC_STATE_LIVE   1
#define GC_STATE_DYING  2

static pthread_mutex_t g_gc_lock = PTHREAD_MUTEX_INITIALIZER;
static JavGCHeader *g_gc_head = NULL;
static JavGCHeader *g_gc_tail = NULL;
static int64_t g_gc_candidates = 0;
static int64_t g_gc_enabled = 1;
static int64_t g_gc_in_progress = 0;
static int64_t g_gc_cycles = 0;
static int64_t g_gc_collected = 0;
static double  g_gc_last_ms = 0.0;
static double  g_gc_total_ms = 0.0;

/* ---------- Per-Thread Exception State (TLS — zero setjmp/longjmp) ---------- */

static _Thread_local int64_t g_try_depth = 0;
static _Thread_local int64_t g_has_exc = 0;
static _Thread_local JavStr *g_exc_type = NULL;
static _Thread_local JavStr *g_exc_msg = NULL;
static _Thread_local char    g_exc_file[512];
static _Thread_local int64_t g_exc_line = 0;

static void record_alloc(int64_t tag) {
    int64_t live = __atomic_add_fetch(&g_live_allocs, 1, __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_total_allocs, 1, __ATOMIC_RELAXED);
    if (tag == JAV_TAG_STR) __atomic_add_fetch(&g_live_str, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_LIST) __atomic_add_fetch(&g_live_list, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_DICT) __atomic_add_fetch(&g_live_dict, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_CLOSURE) __atomic_add_fetch(&g_live_closure, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_CELL) __atomic_add_fetch(&g_live_cell, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_TASK) __atomic_add_fetch(&g_live_task, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_CHANNEL) __atomic_add_fetch(&g_live_channel, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_MUTEX) __atomic_add_fetch(&g_live_mutex, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_SEM) __atomic_add_fetch(&g_live_sem, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_PTR) __atomic_add_fetch(&g_live_ptr, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_FFI_LIB || tag == JAV_TAG_FFI_FN) __atomic_add_fetch(&g_live_ffi, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_THREAD) __atomic_add_fetch(&g_live_thread, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_TMUTEX || tag == JAV_TAG_TSEM || tag == JAV_TAG_TCHAN) __atomic_add_fetch(&g_live_sync, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_ATOMIC_I64) __atomic_add_fetch(&g_live_atomic, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_SOCKET) __atomic_add_fetch(&g_live_socket, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_WS) __atomic_add_fetch(&g_live_ws, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_DB || tag == JAV_TAG_DB_STMT) __atomic_add_fetch(&g_live_db, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_IPC_PIPE || tag == JAV_TAG_SHM) __atomic_add_fetch(&g_live_ipc, 1, __ATOMIC_RELAXED);
    else if (tag >= JAV_TAG_GUI_WINDOW && tag <= JAV_TAG_GUI_CANVAS) __atomic_add_fetch(&g_live_gui, 1, __ATOMIC_RELAXED);
    int64_t peak = __atomic_load_n(&g_peak_allocs, __ATOMIC_RELAXED);
    while (live > peak && !__atomic_compare_exchange_n(&g_peak_allocs, &peak, live, 1, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
}

static void record_free(int64_t tag) {
    __atomic_sub_fetch(&g_live_allocs, 1, __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_total_frees, 1, __ATOMIC_RELAXED);
    if (tag == JAV_TAG_STR) __atomic_sub_fetch(&g_live_str, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_LIST) __atomic_sub_fetch(&g_live_list, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_DICT) __atomic_sub_fetch(&g_live_dict, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_CLOSURE) __atomic_sub_fetch(&g_live_closure, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_CELL) __atomic_sub_fetch(&g_live_cell, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_TASK) __atomic_sub_fetch(&g_live_task, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_CHANNEL) __atomic_sub_fetch(&g_live_channel, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_MUTEX) __atomic_sub_fetch(&g_live_mutex, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_SEM) __atomic_sub_fetch(&g_live_sem, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_PTR) __atomic_sub_fetch(&g_live_ptr, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_FFI_LIB || tag == JAV_TAG_FFI_FN) __atomic_sub_fetch(&g_live_ffi, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_THREAD) __atomic_sub_fetch(&g_live_thread, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_TMUTEX || tag == JAV_TAG_TSEM || tag == JAV_TAG_TCHAN) __atomic_sub_fetch(&g_live_sync, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_ATOMIC_I64) __atomic_sub_fetch(&g_live_atomic, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_SOCKET) __atomic_sub_fetch(&g_live_socket, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_WS) __atomic_sub_fetch(&g_live_ws, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_DB || tag == JAV_TAG_DB_STMT) __atomic_sub_fetch(&g_live_db, 1, __ATOMIC_RELAXED);
    else if (tag == JAV_TAG_IPC_PIPE || tag == JAV_TAG_SHM) __atomic_sub_fetch(&g_live_ipc, 1, __ATOMIC_RELAXED);
    else if (tag >= JAV_TAG_GUI_WINDOW && tag <= JAV_TAG_GUI_CANVAS) __atomic_sub_fetch(&g_live_gui, 1, __ATOMIC_RELAXED);
}

void jav_rt_record_alloc_obj(int64_t tag) { record_alloc(tag); }
void jav_rt_record_free_obj(int64_t tag)  { record_free(tag); }
void jav_rt_worker_enter(void)            { __atomic_add_fetch(&g_active_workers, 1, __ATOMIC_ACQ_REL); }
void jav_rt_worker_leave(void)            { __atomic_sub_fetch(&g_active_workers, 1, __ATOMIC_ACQ_REL); }
int64_t jav_rt_active_workers(void)       { return __atomic_load_n(&g_active_workers, __ATOMIC_ACQUIRE); }

static void gc_track(JavGCHeader *hdr, int64_t kind) {
    hdr->refcount = 1;
    hdr->gc_refs = 0;
    hdr->gc_kind = kind;
    hdr->gc_state = GC_STATE_NORMAL;
    pthread_mutex_lock(&g_gc_lock);
    hdr->gc_prev = g_gc_tail;
    hdr->gc_next = NULL;
    if (g_gc_tail) g_gc_tail->gc_next = hdr;
    else g_gc_head = hdr;
    g_gc_tail = hdr;
    g_gc_candidates++;
    pthread_mutex_unlock(&g_gc_lock);
}

static void gc_untrack_locked(JavGCHeader *hdr) {
    if (hdr->gc_prev) hdr->gc_prev->gc_next = hdr->gc_next;
    else if (g_gc_head == hdr) g_gc_head = hdr->gc_next;
    if (hdr->gc_next) hdr->gc_next->gc_prev = hdr->gc_prev;
    else if (g_gc_tail == hdr) g_gc_tail = hdr->gc_prev;
    hdr->gc_prev = NULL;
    hdr->gc_next = NULL;
    if (g_gc_candidates > 0) g_gc_candidates--;
}

static void gc_untrack(JavGCHeader *hdr) {
    pthread_mutex_lock(&g_gc_lock);
    gc_untrack_locked(hdr);
    pthread_mutex_unlock(&g_gc_lock);
}

void jav_rt_gc_track_obj(JavGCHeader *hdr, int64_t kind) { gc_track(hdr, kind); }
void jav_rt_gc_untrack_obj(JavGCHeader *hdr)             { gc_untrack(hdr); }

static void *rt_malloc(size_t n) {
    void *p = malloc(n > 0 ? n : 1);
    if (!p) {
        fprintf(stderr, "Error in <native-runtime>:\nOut of memory.\n");
        exit(1);
    }
    return p;
}

static void *rt_calloc(size_t count, size_t size) {
    void *p = calloc(count > 0 ? count : 1, size > 0 ? size : 1);
    if (!p) {
        fprintf(stderr, "Error in <native-runtime>:\nOut of memory.\n");
        exit(1);
    }
    return p;
}

static void *rt_realloc(void *p, size_t n) {
    void *np = realloc(p, n > 0 ? n : 1);
    if (!np) {
        fprintf(stderr, "Error in <native-runtime>:\nOut of memory.\n");
        exit(1);
    }
    return np;
}

static double bits_to_f64(int64_t bits) {
    double d;
    memcpy(&d, &bits, sizeof(double));
    return d;
}

static int64_t f64_to_bits(double d) {
    int64_t bits;
    memcpy(&bits, &d, sizeof(int64_t));
    return bits;
}

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}

int64_t jav_rt_abi_version(void) { return JAV_RT_ABI_VERSION; }

void jav_rt_init(void) {
    g_live_allocs = g_live_str = g_live_list = g_live_dict = 0;
    g_live_closure = g_live_cell = g_live_task = 0;
    g_live_channel = g_live_mutex = g_live_sem = 0;
    g_live_ptr = g_live_ffi = g_live_thread = g_live_sync = 0;
    g_live_atomic = g_live_socket = g_live_ws = g_live_db = g_live_ipc = g_live_gui = 0;
    g_active_workers = 0;
    g_gc_deferred = 0;
    g_total_allocs = g_total_frees = g_peak_allocs = 0;
    g_gc_head = g_gc_tail = NULL;
    g_gc_candidates = 0;
    g_gc_enabled = 1;
    g_gc_in_progress = 0;
    g_gc_cycles = g_gc_collected = 0;
    g_gc_last_ms = g_gc_total_ms = 0.0;
    g_try_depth = 0;
    g_has_exc = 0;
    g_exc_type = NULL;
    g_exc_msg = NULL;
    g_exc_file[0] = '\0';
    g_exc_line = 0;
}

void jav_rt_print_stats(void) {
    fprintf(stderr,
        "JAV Native Runtime Stats (ABI v%d):\n"
        "  Total allocations: %lld\n"
        "  Total frees:       %lld\n"
        "  Peak live objects: %lld\n"
        "  Live objects:      %lld (str=%lld, list=%lld, dict=%lld, closure=%lld, cell=%lld, task=%lld, chan=%lld, mutex=%lld, sem=%lld, ptr=%lld, ffi=%lld, thread=%lld, sync=%lld, atomic=%lld, sock=%lld, ws=%lld, db=%lld, ipc=%lld)\n",
        JAV_RT_ABI_VERSION,
        (long long)__atomic_load_n(&g_total_allocs, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_total_frees, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_peak_allocs, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_allocs, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_str, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_list, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_dict, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_closure, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_cell, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_task, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_channel, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_mutex, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_sem, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_ptr, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_ffi, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_thread, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_sync, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_atomic, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_socket, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_ws, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_db, __ATOMIC_RELAXED),
        (long long)__atomic_load_n(&g_live_ipc, __ATOMIC_RELAXED));
}

void jav_rt_gc_print_stats(void) {
    fprintf(stderr,
        "JAV Native Cycle GC Stats:\n"
        "  Enabled:           %s\n"
        "  GC cycles:         %lld\n"
        "  Deferred cycles:   %lld\n"
        "  Candidates:        %lld\n"
        "  Collected objects: %lld\n"
        "  Last cycle time:   %.3f ms\n"
        "  Total GC time:     %.3f ms\n",
        g_gc_enabled ? "yes" : "no",
        (long long)g_gc_cycles,
        (long long)__atomic_load_n(&g_gc_deferred, __ATOMIC_RELAXED),
        (long long)g_gc_candidates,
        (long long)g_gc_collected,
        g_gc_last_ms,
        g_gc_total_ms);
}

void jav_rt_shutdown(void) {
    jav_rt_scheduler_shutdown();
    jav_rt_gui_shutdown();
    const char *auto_gc = getenv("JAV_RT_AUTO_GC");
    const char *gc_stats_env = getenv("JAV_RT_REPORT_GC_STATS");
    const char *stats_env = getenv("JAV_RT_REPORT_STATS");
    const char *leaks_env = getenv("JAV_RT_REPORT_LEAKS");

    /* Run final cycle collection when enabled so unreachable cycles are reclaimed before leak report */
    if (g_gc_enabled && g_gc_candidates > 0 && (!auto_gc || auto_gc[0] != '0')) {
        jav_rt_gc_collect();
    }

    if (g_has_exc) {
        fprintf(stderr, "Error in %s, line %lld:\n%s\n",
                g_exc_file[0] ? g_exc_file : "<native>",
                (long long)g_exc_line,
                g_exc_msg ? g_exc_msg->data : "Unhandled runtime error.");
        jav_rt_exc_clear();
    }

    if (stats_env && stats_env[0] == '1') {
        jav_rt_print_stats();
    }
    if (gc_stats_env && gc_stats_env[0] == '1') {
        jav_rt_gc_print_stats();
    }
    if ((!stats_env || stats_env[0] != '1') && leaks_env && leaks_env[0] == '1') {
        fprintf(stderr,
                "JAV Native Leak Check: live=%lld (str=%lld, list=%lld, dict=%lld, closure=%lld, cell=%lld, task=%lld, chan=%lld, mutex=%lld, sem=%lld, ptr=%lld, ffi=%lld, thread=%lld, sync=%lld, atomic=%lld, sock=%lld, ws=%lld, db=%lld, ipc=%lld)\n",
                (long long)__atomic_load_n(&g_live_allocs, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_str, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_list, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_dict, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_closure, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_cell, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_task, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_channel, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_mutex, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_sem, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_ptr, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_ffi, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_thread, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_sync, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_atomic, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_socket, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_ws, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_db, __ATOMIC_RELAXED),
                (long long)__atomic_load_n(&g_live_ipc, __ATOMIC_RELAXED));
    }
}

int64_t jav_rt_live_allocs(void)  { return __atomic_load_n(&g_live_allocs, __ATOMIC_RELAXED); }
int64_t jav_rt_live_str(void)     { return __atomic_load_n(&g_live_str, __ATOMIC_RELAXED); }
int64_t jav_rt_live_list(void)    { return __atomic_load_n(&g_live_list, __ATOMIC_RELAXED); }
int64_t jav_rt_live_dict(void)    { return __atomic_load_n(&g_live_dict, __ATOMIC_RELAXED); }
int64_t jav_rt_live_closure(void) { return __atomic_load_n(&g_live_closure, __ATOMIC_RELAXED); }
int64_t jav_rt_live_cell(void)    { return __atomic_load_n(&g_live_cell, __ATOMIC_RELAXED); }
int64_t jav_rt_live_task(void)    { return __atomic_load_n(&g_live_task, __ATOMIC_RELAXED); }
int64_t jav_rt_live_channel(void) { return __atomic_load_n(&g_live_channel, __ATOMIC_RELAXED); }
int64_t jav_rt_live_mutex(void)   { return __atomic_load_n(&g_live_mutex, __ATOMIC_RELAXED); }
int64_t jav_rt_live_sem(void)     { return __atomic_load_n(&g_live_sem, __ATOMIC_RELAXED); }
int64_t jav_rt_live_ptr(void)     { return __atomic_load_n(&g_live_ptr, __ATOMIC_RELAXED); }
int64_t jav_rt_live_ffi(void)     { return __atomic_load_n(&g_live_ffi, __ATOMIC_RELAXED); }
int64_t jav_rt_live_thread(void)  { return __atomic_load_n(&g_live_thread, __ATOMIC_RELAXED); }
int64_t jav_rt_live_sync(void)    { return __atomic_load_n(&g_live_sync, __ATOMIC_RELAXED); }
int64_t jav_rt_live_atomic(void)  { return __atomic_load_n(&g_live_atomic, __ATOMIC_RELAXED); }
int64_t jav_rt_live_socket(void)  { return __atomic_load_n(&g_live_socket, __ATOMIC_RELAXED); }
int64_t jav_rt_live_ws(void)      { return __atomic_load_n(&g_live_ws, __ATOMIC_RELAXED); }
int64_t jav_rt_live_db(void)      { return __atomic_load_n(&g_live_db, __ATOMIC_RELAXED); }
int64_t jav_rt_live_ipc(void)     { return __atomic_load_n(&g_live_ipc, __ATOMIC_RELAXED); }
int64_t jav_rt_live_gui(void)     { return __atomic_load_n(&g_live_gui, __ATOMIC_RELAXED); }
int64_t jav_rt_gc_deferred(void)  { return __atomic_load_n(&g_gc_deferred, __ATOMIC_RELAXED); }
int64_t jav_rt_total_allocs(void) { return __atomic_load_n(&g_total_allocs, __ATOMIC_RELAXED); }
int64_t jav_rt_total_frees(void)  { return __atomic_load_n(&g_total_frees, __ATOMIC_RELAXED); }
int64_t jav_rt_peak_allocs(void)  { return __atomic_load_n(&g_peak_allocs, __ATOMIC_RELAXED); }

/* ---------- Exception Handling ---------- */

void jav_rt_try_push(void) { g_try_depth++; }
void jav_rt_try_pop(void)  { if (g_try_depth > 0) g_try_depth--; }
int64_t jav_rt_exc_has(void) { return g_has_exc; }

JavStr *jav_rt_exc_message(void) {
    if (!g_exc_msg) return jav_rt_str_from_cstr("");
    return jav_rt_str_retain(g_exc_msg);
}

JavStr *jav_rt_exc_type(void) {
    if (!g_exc_type) return jav_rt_str_from_cstr("RuntimeError");
    return jav_rt_str_retain(g_exc_type);
}

void jav_rt_exc_clear(void) {
    g_has_exc = 0;
    if (g_exc_type) { jav_rt_str_release(g_exc_type); g_exc_type = NULL; }
    if (g_exc_msg)  { jav_rt_str_release(g_exc_msg);  g_exc_msg = NULL; }
    g_exc_file[0] = '\0';
    g_exc_line = 0;
}

void jav_rt_exc_set(const char *exc_type, const char *msg, const char *filename, int64_t line) {
    jav_rt_exc_clear();
    g_has_exc = 1;
    g_exc_type = jav_rt_str_from_cstr(exc_type ? exc_type : "RuntimeError");
    g_exc_msg = jav_rt_str_from_cstr(msg ? msg : "Runtime error.");
    snprintf(g_exc_file, sizeof(g_exc_file), "%s", filename ? filename : "<native>");
    g_exc_line = line;
}

void jav_rt_exc_rethrow(void) {
    if (!g_has_exc) return;
    if (g_try_depth > 0) return;
    fprintf(stderr, "Error in %s, line %lld:\n%s\n",
            g_exc_file[0] ? g_exc_file : "<native>",
            (long long)g_exc_line,
            g_exc_msg ? g_exc_msg->data : "Runtime error.");
    fflush(stderr);
    jav_rt_exc_clear();
    exit(1);
}

void jav_rt_panic_typed(const char *exc_type, const char *msg, const char *filename, int64_t line) {
    if (g_try_depth > 0) {
        jav_rt_exc_set(exc_type, msg, filename, line);
        return;
    }
    fprintf(stderr, "Error in %s, line %lld:\n%s\n",
            filename ? filename : "<native>",
            (long long)line,
            msg ? msg : "Runtime error.");
    fflush(stderr);
    exit(1);
}

void jav_rt_panic(const char *msg, const char *filename, int64_t line) {
    jav_rt_panic_typed("RuntimeError", msg, filename, line);
}

void jav_rt_panic_div_zero(const char *filename, int64_t line) {
    jav_rt_panic_typed("ZeroDivisionError", "Cannot divide by zero.", filename, line);
}

void jav_rt_panic_mod_zero(const char *filename, int64_t line) {
    jav_rt_panic_typed("ZeroDivisionError", "Cannot divide by zero when finding remainder.", filename, line);
}

void jav_rt_check_repeat(int64_t count, const char *filename, int64_t line) {
    if (count < 0) {
        char buf[128];
        snprintf(buf, sizeof(buf), "Repeat count cannot be negative (%lld).", (long long)count);
        jav_rt_panic_typed("RuntimeError", buf, filename, line);
    }
}

/* ---------- Core Math Helpers ---------- */

int64_t jav_rt_mod_i64(int64_t a, int64_t b, const char *filename, int64_t line) {
    if (b == 0) { jav_rt_panic_mod_zero(filename, line); return 0; }
    int64_t r = a % b;
    if ((r != 0) && ((r < 0) != (b < 0))) r += b;
    return r;
}

int64_t jav_rt_pow_i64(int64_t base, int64_t exp, const char *filename, int64_t line) {
    if (exp < 0) {
        if (base == 0) {
            jav_rt_panic_typed("ZeroDivisionError", "Cannot raise zero to a negative power.", filename, line);
            return 0;
        }
        return (int64_t)pow((double)base, (double)exp);
    }
    int64_t result = 1, b = base, e = exp;
    while (e > 0) {
        if (e & 1) result *= b;
        e >>= 1;
        if (e > 0) b *= b;
    }
    return result;
}

double jav_rt_mod_f64(double a, double b, const char *filename, int64_t line) {
    if (b == 0.0) { jav_rt_panic_mod_zero(filename, line); return 0.0; }
    double r = fmod(a, b);
    if ((r != 0.0) && ((r < 0.0) != (b < 0.0))) r += b;
    return r;
}

double  jav_rt_pow_f64(double base, double exp) { return pow(base, exp); }
int64_t jav_rt_abs_i64(int64_t v) { return v < 0 ? -v : v; }
double  jav_rt_abs_f64(double v) { return fabs(v); }

/* ---------- Reference Counting Dispatch ---------- */

void jav_rt_retain_val(int64_t bits, int64_t tag) {
    if (bits == 0) return;
    if (tag == JAV_TAG_STR) jav_rt_str_retain((JavStr *)(uintptr_t)bits);
    else if (tag == JAV_TAG_LIST) jav_rt_list_retain((JavList *)(uintptr_t)bits);
    else if (tag == JAV_TAG_DICT) jav_rt_dict_retain((JavDict *)(uintptr_t)bits);
    else if (tag == JAV_TAG_CLOSURE) jav_rt_closure_retain((JavClosure *)(uintptr_t)bits);
    else if (tag == JAV_TAG_CELL) jav_rt_cell_retain((JavCell *)(uintptr_t)bits);
    else if (tag == JAV_TAG_TASK) jav_rt_task_retain((JavTask *)(uintptr_t)bits);
    else if (tag == JAV_TAG_CHANNEL) jav_rt_channel_retain((JavChannel *)(uintptr_t)bits);
    else if (tag == JAV_TAG_MUTEX) jav_rt_mutex_retain((JavMutex *)(uintptr_t)bits);
    else if (tag == JAV_TAG_SEM) jav_rt_sem_retain((JavSemaphore *)(uintptr_t)bits);
    else if (tag == JAV_TAG_PTR) jav_rt_ptr_retain((JavPtr *)(uintptr_t)bits);
    else if (tag == JAV_TAG_FFI_LIB) jav_rt_ffi_lib_retain((JavFfiLib *)(uintptr_t)bits);
    else if (tag == JAV_TAG_FFI_FN) jav_rt_ffi_fn_retain((JavFfiFn *)(uintptr_t)bits);
    else if (tag == JAV_TAG_THREAD) jav_rt_thread_retain((JavThreadHandle *)(uintptr_t)bits);
    else if (tag == JAV_TAG_TMUTEX) jav_rt_tmutex_retain((JavTMutex *)(uintptr_t)bits);
    else if (tag == JAV_TAG_TSEM) jav_rt_tsem_retain((JavTSem *)(uintptr_t)bits);
    else if (tag == JAV_TAG_TCHAN) jav_rt_tchan_retain((JavTChan *)(uintptr_t)bits);
    else if (tag == JAV_TAG_ATOMIC_I64) jav_rt_atomic_i64_retain((JavAtomicI64 *)(uintptr_t)bits);
    else if (tag == JAV_TAG_SOCKET) jav_rt_socket_retain((JavSocket *)(uintptr_t)bits);
    else if (tag == JAV_TAG_WS) jav_rt_ws_retain((JavWebSocket *)(uintptr_t)bits);
    else if (tag == JAV_TAG_DB) jav_rt_db_retain((JavDB *)(uintptr_t)bits);
    else if (tag == JAV_TAG_DB_STMT) jav_rt_db_stmt_retain((JavDBStmt *)(uintptr_t)bits);
    else if (tag == JAV_TAG_IPC_PIPE) jav_rt_pipe_retain((JavIpcPipe *)(uintptr_t)bits);
    else if (tag == JAV_TAG_SHM) jav_rt_shm_retain((JavShm *)(uintptr_t)bits);
    else if (tag == JAV_TAG_GUI_WINDOW) jav_rt_gui_window_retain((JavGuiWindow *)(uintptr_t)bits);
    else if (tag == JAV_TAG_GUI_WIDGET) jav_rt_gui_widget_retain((JavGuiWidget *)(uintptr_t)bits);
    else if (tag == JAV_TAG_GUI_LAYOUT) jav_rt_gui_layout_retain((JavGuiLayout *)(uintptr_t)bits);
    else if (tag == JAV_TAG_GUI_CANVAS) jav_rt_gui_canvas_retain((JavGuiCanvas *)(uintptr_t)bits);
}

void jav_rt_release_val(int64_t bits, int64_t tag) {
    if (bits == 0) return;
    if (tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)bits);
    else if (tag == JAV_TAG_LIST) jav_rt_list_release((JavList *)(uintptr_t)bits);
    else if (tag == JAV_TAG_DICT) jav_rt_dict_release((JavDict *)(uintptr_t)bits);
    else if (tag == JAV_TAG_CLOSURE) jav_rt_closure_release((JavClosure *)(uintptr_t)bits);
    else if (tag == JAV_TAG_CELL) jav_rt_cell_release((JavCell *)(uintptr_t)bits);
    else if (tag == JAV_TAG_TASK) jav_rt_task_release((JavTask *)(uintptr_t)bits);
    else if (tag == JAV_TAG_CHANNEL) jav_rt_channel_release((JavChannel *)(uintptr_t)bits);
    else if (tag == JAV_TAG_MUTEX) jav_rt_mutex_release((JavMutex *)(uintptr_t)bits);
    else if (tag == JAV_TAG_SEM) jav_rt_sem_release((JavSemaphore *)(uintptr_t)bits);
    else if (tag == JAV_TAG_PTR) jav_rt_ptr_release((JavPtr *)(uintptr_t)bits);
    else if (tag == JAV_TAG_FFI_LIB) jav_rt_ffi_lib_release((JavFfiLib *)(uintptr_t)bits);
    else if (tag == JAV_TAG_FFI_FN) jav_rt_ffi_fn_release((JavFfiFn *)(uintptr_t)bits);
    else if (tag == JAV_TAG_THREAD) jav_rt_thread_release((JavThreadHandle *)(uintptr_t)bits);
    else if (tag == JAV_TAG_TMUTEX) jav_rt_tmutex_release((JavTMutex *)(uintptr_t)bits);
    else if (tag == JAV_TAG_TSEM) jav_rt_tsem_release((JavTSem *)(uintptr_t)bits);
    else if (tag == JAV_TAG_TCHAN) jav_rt_tchan_release((JavTChan *)(uintptr_t)bits);
    else if (tag == JAV_TAG_ATOMIC_I64) jav_rt_atomic_i64_release((JavAtomicI64 *)(uintptr_t)bits);
    else if (tag == JAV_TAG_SOCKET) jav_rt_socket_release((JavSocket *)(uintptr_t)bits);
    else if (tag == JAV_TAG_WS) jav_rt_ws_release((JavWebSocket *)(uintptr_t)bits);
    else if (tag == JAV_TAG_DB) jav_rt_db_release((JavDB *)(uintptr_t)bits);
    else if (tag == JAV_TAG_DB_STMT) jav_rt_db_stmt_release((JavDBStmt *)(uintptr_t)bits);
    else if (tag == JAV_TAG_IPC_PIPE) jav_rt_pipe_release((JavIpcPipe *)(uintptr_t)bits);
    else if (tag == JAV_TAG_SHM) jav_rt_shm_release((JavShm *)(uintptr_t)bits);
    else if (tag == JAV_TAG_GUI_WINDOW) jav_rt_gui_window_release((JavGuiWindow *)(uintptr_t)bits);
    else if (tag == JAV_TAG_GUI_WIDGET) jav_rt_gui_widget_release((JavGuiWidget *)(uintptr_t)bits);
    else if (tag == JAV_TAG_GUI_LAYOUT) jav_rt_gui_layout_release((JavGuiLayout *)(uintptr_t)bits);
    else if (tag == JAV_TAG_GUI_CANVAS) jav_rt_gui_canvas_release((JavGuiCanvas *)(uintptr_t)bits);
}

/* ---------- Strings ---------- */

static JavStr *str_alloc_copy(const char *data, int64_t len) {
    JavStr *s = (JavStr *)rt_malloc(sizeof(JavStr));
    char *buf = (char *)rt_malloc((size_t)len + 1);
    if (len > 0) memcpy(buf, data, (size_t)len);
    buf[len] = '\0';
    s->refcount = 1;
    s->length = len;
    s->data = buf;
    record_alloc(JAV_TAG_STR);
    return s;
}

JavStr *jav_rt_str_from_len(const char *data, int64_t len) {
    return str_alloc_copy(data ? data : "", len > 0 ? len : 0);
}

JavStr *jav_rt_str_from_cstr(const char *cstr) {
    if (!cstr) return str_alloc_copy("", 0);
    return str_alloc_copy(cstr, (int64_t)strlen(cstr));
}

JavStr *jav_rt_str_retain(JavStr *s) {
    if (!s) return s;
    int64_t rc = jav_rc_load(&s->refcount);
    if (rc == JAV_IMMORTAL_REF) return s;
    if (rc <= 0) jav_rt_panic("Use-after-free detected on string retain.", "<native>", 0);
    jav_rc_inc(&s->refcount);
    return s;
}

void jav_rt_str_release(JavStr *s) {
    if (!s) return;
    int64_t rc = jav_rc_load(&s->refcount);
    if (rc == JAV_IMMORTAL_REF) return;
    if (rc <= 0) jav_rt_panic("Double-free detected on string release.", "<native>", 0);
    if (jav_rc_dec(&s->refcount) == 0) {
        free(s->data);
        free(s);
        record_free(JAV_TAG_STR);
    }
}

static void fmt_double(double d, char *buf, size_t buf_size) {
    if (isnan(d)) snprintf(buf, buf_size, "nan");
    else if (isinf(d)) snprintf(buf, buf_size, d < 0 ? "-inf" : "inf");
    else if (floor(d) == d && fabs(d) < 1e15) snprintf(buf, buf_size, "%.1f", d);
    else {
        snprintf(buf, buf_size, "%.15g", d);
        if (strtod(buf, NULL) != d) snprintf(buf, buf_size, "%.17g", d);
    }
}

static JavStr *format_list_seen(JavList *list, const void **seen, int depth);
static JavStr *format_dict_seen(JavDict *dict, const void **seen, int depth);

static int ptr_in_seen(const void *ptr, const void **seen, int depth) {
    for (int i = 0; i < depth; i++) {
        if (seen[i] == ptr) return 1;
    }
    return 0;
}

static void sb_append(char **buf, size_t *len, size_t *cap, const char *data, size_t n) {
    while (*len + n + 4 >= *cap) {
        *cap *= 2;
        *buf = (char *)rt_realloc(*buf, *cap);
    }
    if (n > 0) {
        memcpy(*buf + *len, data, n);
        *len += n;
    }
}

static JavStr *format_value_seen(int64_t bits, int64_t tag, int nested, const void **seen, int depth) {
    char buf[128];
    switch (tag) {
        case JAV_TAG_NONE:    return jav_rt_str_from_cstr("nothing");
        case JAV_TAG_BOOL:    return jav_rt_str_from_cstr(bits ? "true" : "false");
        case JAV_TAG_I64:
            snprintf(buf, sizeof(buf), "%lld", (long long)bits);
            return jav_rt_str_from_cstr(buf);
        case JAV_TAG_F64:
            fmt_double(bits_to_f64(bits), buf, sizeof(buf));
            return jav_rt_str_from_cstr(buf);
        case JAV_TAG_STR: {
            JavStr *s = (JavStr *)(uintptr_t)bits;
            if (!s) return jav_rt_str_from_cstr("");
            if (!nested) return jav_rt_str_retain(s);
            size_t out_len = (size_t)s->length + 2;
            char *tmp = (char *)rt_malloc(out_len + 1);
            tmp[0] = '\'';
            if (s->length > 0) memcpy(tmp + 1, s->data, (size_t)s->length);
            tmp[out_len - 1] = '\'';
            tmp[out_len] = '\0';
            JavStr *res = str_alloc_copy(tmp, (int64_t)out_len);
            free(tmp);
            return res;
        }
        case JAV_TAG_LIST:    return format_list_seen((JavList *)(uintptr_t)bits, seen, depth);
        case JAV_TAG_DICT:    return format_dict_seen((JavDict *)(uintptr_t)bits, seen, depth);
        case JAV_TAG_CLOSURE: return jav_rt_str_from_cstr("<closure>");
        case JAV_TAG_CELL:    return jav_rt_str_from_cstr("<cell>");
        case JAV_TAG_TASK:    return jav_rt_str_from_cstr("<task>");
        case JAV_TAG_CHANNEL: return jav_rt_str_from_cstr("<channel>");
        case JAV_TAG_MUTEX:   return jav_rt_str_from_cstr("<mutex>");
        case JAV_TAG_SEM:     return jav_rt_str_from_cstr("<semaphore>");
        case JAV_TAG_PTR:     return jav_rt_str_from_cstr("<pointer>");
        case JAV_TAG_FFI_LIB: return jav_rt_str_from_cstr("<ffi_library>");
        case JAV_TAG_FFI_FN:  return jav_rt_str_from_cstr("<ffi_function>");
        case JAV_TAG_THREAD:  return jav_rt_str_from_cstr("<thread>");
        case JAV_TAG_TMUTEX:  return jav_rt_str_from_cstr("<thread_mutex>");
        case JAV_TAG_TSEM:    return jav_rt_str_from_cstr("<thread_semaphore>");
        case JAV_TAG_TCHAN:      return jav_rt_str_from_cstr("<thread_channel>");
        case JAV_TAG_ATOMIC_I64: return jav_rt_str_from_cstr("<atomic_i64>");
        case JAV_TAG_SOCKET:     return jav_rt_str_from_cstr("<socket>");
        case JAV_TAG_WS:         return jav_rt_str_from_cstr("<websocket>");
        case JAV_TAG_DB:         return jav_rt_str_from_cstr("<database>");
        case JAV_TAG_DB_STMT:    return jav_rt_str_from_cstr("<db_statement>");
        case JAV_TAG_IPC_PIPE:   return jav_rt_str_from_cstr("<pipe>");
        case JAV_TAG_SHM:        return jav_rt_str_from_cstr("<shared_memory>");
        case JAV_TAG_GUI_WINDOW: return jav_rt_str_from_cstr("<gui_window>");
        case JAV_TAG_GUI_WIDGET: return jav_rt_str_from_cstr("<gui_widget>");
        case JAV_TAG_GUI_LAYOUT: return jav_rt_str_from_cstr("<gui_layout>");
        case JAV_TAG_GUI_CANVAS: return jav_rt_str_from_cstr("<gui_canvas>");
        default:              return jav_rt_str_from_cstr("unknown");
    }
}

static JavStr *format_list_seen(JavList *list, const void **seen, int depth) {
    if (!list) return jav_rt_str_from_cstr("[]");
    if (ptr_in_seen(list, seen, depth) || depth >= 64) return jav_rt_str_from_cstr("[...]");
    seen[depth] = list;
    size_t cap = 64, len = 0;
    char *buf = (char *)rt_malloc(cap);
    sb_append(&buf, &len, &cap, "[", 1);
    for (int64_t i = 0; i < list->length; i++) {
        if (i > 0) sb_append(&buf, &len, &cap, ", ", 2);
        JavStr *part = format_value_seen(list->items[i].bits, list->items[i].tag, 1, seen, depth + 1);
        sb_append(&buf, &len, &cap, part->data, (size_t)part->length);
        jav_rt_str_release(part);
    }
    sb_append(&buf, &len, &cap, "]", 1);
    buf[len] = '\0';
    JavStr *res = str_alloc_copy(buf, (int64_t)len);
    free(buf);
    return res;
}

static JavStr *format_dict_seen(JavDict *dict, const void **seen, int depth) {
    if (!dict) return jav_rt_str_from_cstr("{}");
    if (ptr_in_seen(dict, seen, depth) || depth >= 64) return jav_rt_str_from_cstr("{...}");
    seen[depth] = dict;
    size_t cap = 64, len = 0;
    char *buf = (char *)rt_malloc(cap);
    sb_append(&buf, &len, &cap, "{", 1);
    int first = 1;
    for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
        if (dict->entries[idx].state != JAV_ENTRY_OCCUPIED) continue;
        if (!first) sb_append(&buf, &len, &cap, ", ", 2);
        first = 0;
        JavStr *k = format_value_seen(dict->entries[idx].key.bits, dict->entries[idx].key.tag, 1, seen, depth + 1);
        JavStr *v = format_value_seen(dict->entries[idx].value.bits, dict->entries[idx].value.tag, 1, seen, depth + 1);
        sb_append(&buf, &len, &cap, k->data, (size_t)k->length);
        sb_append(&buf, &len, &cap, ": ", 2);
        sb_append(&buf, &len, &cap, v->data, (size_t)v->length);
        jav_rt_str_release(k);
        jav_rt_str_release(v);
    }
    sb_append(&buf, &len, &cap, "}", 1);
    buf[len] = '\0';
    JavStr *res = str_alloc_copy(buf, (int64_t)len);
    free(buf);
    return res;
}

JavStr *jav_rt_format_value(int64_t bits, int64_t tag, int nested) {
    const void *seen[64];
    return format_value_seen(bits, tag, nested, seen, 0);
}

JavStr *jav_rt_to_text(int64_t bits, int64_t tag) {
    return jav_rt_format_value(bits, tag, 0);
}

JavStr *jav_rt_type_of(int64_t tag) {
    switch (tag) {
        case JAV_TAG_NONE:    return jav_rt_str_from_cstr("nothing");
        case JAV_TAG_BOOL:    return jav_rt_str_from_cstr("boolean");
        case JAV_TAG_I64:     return jav_rt_str_from_cstr("number");
        case JAV_TAG_F64:     return jav_rt_str_from_cstr("decimal");
        case JAV_TAG_STR:     return jav_rt_str_from_cstr("text");
        case JAV_TAG_LIST:    return jav_rt_str_from_cstr("list");
        case JAV_TAG_DICT:    return jav_rt_str_from_cstr("dictionary");
        case JAV_TAG_CLOSURE: return jav_rt_str_from_cstr("function");
        case JAV_TAG_TASK:    return jav_rt_str_from_cstr("task");
        case JAV_TAG_CHANNEL: return jav_rt_str_from_cstr("channel");
        case JAV_TAG_MUTEX:   return jav_rt_str_from_cstr("mutex");
        case JAV_TAG_SEM:     return jav_rt_str_from_cstr("semaphore");
        case JAV_TAG_PTR:     return jav_rt_str_from_cstr("pointer");
        case JAV_TAG_FFI_LIB: return jav_rt_str_from_cstr("ffi_library");
        case JAV_TAG_FFI_FN:  return jav_rt_str_from_cstr("ffi_function");
        case JAV_TAG_THREAD:  return jav_rt_str_from_cstr("thread");
        case JAV_TAG_TMUTEX:  return jav_rt_str_from_cstr("thread_mutex");
        case JAV_TAG_TSEM:    return jav_rt_str_from_cstr("thread_semaphore");
        case JAV_TAG_TCHAN:      return jav_rt_str_from_cstr("thread_channel");
        case JAV_TAG_ATOMIC_I64: return jav_rt_str_from_cstr("atomic_i64");
        case JAV_TAG_SOCKET:     return jav_rt_str_from_cstr("socket");
        case JAV_TAG_WS:         return jav_rt_str_from_cstr("websocket");
        case JAV_TAG_DB:         return jav_rt_str_from_cstr("database");
        case JAV_TAG_DB_STMT:    return jav_rt_str_from_cstr("db_statement");
        case JAV_TAG_IPC_PIPE:   return jav_rt_str_from_cstr("pipe");
        case JAV_TAG_SHM:        return jav_rt_str_from_cstr("shared_memory");
        case JAV_TAG_GUI_WINDOW: return jav_rt_str_from_cstr("gui_window");
        case JAV_TAG_GUI_WIDGET: return jav_rt_str_from_cstr("gui_widget");
        case JAV_TAG_GUI_LAYOUT: return jav_rt_str_from_cstr("gui_layout");
        case JAV_TAG_GUI_CANVAS: return jav_rt_str_from_cstr("gui_canvas");
        default:              return jav_rt_str_from_cstr("unknown");
    }
}

int64_t jav_rt_to_bool(int64_t bits, int64_t tag) {
    switch (tag) {
        case JAV_TAG_NONE: return 0;
        case JAV_TAG_BOOL: return bits != 0 ? 1 : 0;
        case JAV_TAG_I64:  return bits != 0 ? 1 : 0;
        case JAV_TAG_F64:  return bits_to_f64(bits) != 0.0 ? 1 : 0;
        case JAV_TAG_STR:  return bits && ((JavStr *)(uintptr_t)bits)->length > 0 ? 1 : 0;
        case JAV_TAG_LIST: return bits && ((JavList *)(uintptr_t)bits)->length > 0 ? 1 : 0;
        case JAV_TAG_DICT: return bits && ((JavDict *)(uintptr_t)bits)->length > 0 ? 1 : 0;
        default:           return 1;
    }
}

int64_t jav_rt_to_i64(int64_t bits, int64_t tag, const char *filename, int64_t line) {
    if (tag == JAV_TAG_I64) return bits;
    if (tag == JAV_TAG_F64) return (int64_t)bits_to_f64(bits);
    if (tag == JAV_TAG_BOOL) return bits ? 1 : 0;
    if (tag == JAV_TAG_STR && bits) {
        JavStr *s = (JavStr *)(uintptr_t)bits;
        char *endp = NULL;
        errno = 0;
        long long v = strtoll(s->data, &endp, 10);
        if (errno == 0 && endp && endp != s->data) {
            while (*endp && isspace((unsigned char)*endp)) endp++;
            if (*endp == '\0') return (int64_t)v;
        }
        jav_rt_panic_typed("TypeError", "Cannot convert text to whole number.", filename, line);
        return 0;
    }
    jav_rt_panic_typed("TypeError", "Cannot convert value to whole number.", filename, line);
    return 0;
}

double jav_rt_to_f64(int64_t bits, int64_t tag, const char *filename, int64_t line) {
    if (tag == JAV_TAG_F64) return bits_to_f64(bits);
    if (tag == JAV_TAG_I64) return (double)bits;
    if (tag == JAV_TAG_BOOL) return bits ? 1.0 : 0.0;
    if (tag == JAV_TAG_STR && bits) {
        JavStr *s = (JavStr *)(uintptr_t)bits;
        char *endp = NULL;
        errno = 0;
        double v = strtod(s->data, &endp);
        if (errno == 0 && endp && endp != s->data) {
            while (*endp && isspace((unsigned char)*endp)) endp++;
            if (*endp == '\0') return v;
        }
        jav_rt_panic_typed("TypeError", "Cannot convert text to decimal.", filename, line);
        return 0.0;
    }
    jav_rt_panic_typed("TypeError", "Cannot convert value to decimal.", filename, line);
    return 0.0;
}

JavStr *jav_rt_str_concat(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag) {
    JavStr *sa = jav_rt_format_value(a_bits, a_tag, 0);
    JavStr *sb = jav_rt_format_value(b_bits, b_tag, 0);
    int64_t total = sa->length + sb->length;
    char *buf = (char *)rt_malloc((size_t)total + 1);
    if (sa->length > 0) memcpy(buf, sa->data, (size_t)sa->length);
    if (sb->length > 0) memcpy(buf + sa->length, sb->data, (size_t)sb->length);
    buf[total] = '\0';
    JavStr *res = str_alloc_copy(buf, total);
    free(buf);
    jav_rt_str_release(sa);
    jav_rt_str_release(sb);
    return res;
}

JavStr *jav_rt_str_repeat(JavStr *s, int64_t count) {
    if (count <= 0 || !s || s->length == 0) return str_alloc_copy("", 0);
    int64_t total = s->length * count;
    char *buf = (char *)rt_malloc((size_t)total + 1);
    for (int64_t i = 0; i < count; i++) memcpy(buf + i * s->length, s->data, (size_t)s->length);
    buf[total] = '\0';
    JavStr *res = str_alloc_copy(buf, total);
    free(buf);
    return res;
}

int64_t jav_rt_str_len(JavStr *s) { return s ? s->length : 0; }

JavStr *jav_rt_str_get(JavStr *s, int64_t index, const char *filename, int64_t line) {
    if (!s) { jav_rt_panic_typed("IndexError", "Cannot index empty string.", filename, line); return jav_rt_str_from_cstr(""); }
    int64_t idx = index < 0 ? s->length + index : index;
    if (idx < 0 || idx >= s->length) {
        char buf[128];
        snprintf(buf, sizeof(buf), "Index %lld is out of range for length %lld.", (long long)index, (long long)s->length);
        jav_rt_panic_typed("IndexError", buf, filename, line);
        return jav_rt_str_from_cstr("");
    }
    return str_alloc_copy(s->data + idx, 1);
}

int64_t jav_rt_str_eq(JavStr *a, JavStr *b) {
    if (!a || !b) return a == b;
    if (a->length != b->length) return 0;
    return memcmp(a->data, b->data, (size_t)a->length) == 0 ? 1 : 0;
}

int64_t jav_rt_str_cmp(JavStr *a, JavStr *b) {
    if (!a || !b) return 0;
    return (int64_t)strcmp(a->data, b->data);
}

int64_t jav_rt_str_contains(JavStr *haystack, JavStr *needle) {
    if (!haystack || !needle) return 0;
    return strstr(haystack->data, needle->data) != NULL ? 1 : 0;
}

int64_t jav_rt_str_starts_with(JavStr *s, JavStr *prefix) {
    if (!s || !prefix) return 0;
    if (prefix->length > s->length) return 0;
    return memcmp(s->data, prefix->data, (size_t)prefix->length) == 0 ? 1 : 0;
}

int64_t jav_rt_str_ends_with(JavStr *s, JavStr *suffix) {
    if (!s || !suffix) return 0;
    if (suffix->length > s->length) return 0;
    return memcmp(s->data + s->length - suffix->length, suffix->data, (size_t)suffix->length) == 0 ? 1 : 0;
}

JavStr *jav_rt_str_upper(JavStr *s) {
    if (!s) return str_alloc_copy("", 0);
    char *buf = (char *)rt_malloc((size_t)s->length + 1);
    for (int64_t i = 0; i < s->length; i++) buf[i] = (char)toupper((unsigned char)s->data[i]);
    buf[s->length] = '\0';
    JavStr *res = str_alloc_copy(buf, s->length);
    free(buf);
    return res;
}

JavStr *jav_rt_str_lower(JavStr *s) {
    if (!s) return str_alloc_copy("", 0);
    char *buf = (char *)rt_malloc((size_t)s->length + 1);
    for (int64_t i = 0; i < s->length; i++) buf[i] = (char)tolower((unsigned char)s->data[i]);
    buf[s->length] = '\0';
    JavStr *res = str_alloc_copy(buf, s->length);
    free(buf);
    return res;
}

JavStr *jav_rt_str_trim(JavStr *s) {
    if (!s) return str_alloc_copy("", 0);
    int64_t start = 0, end = s->length;
    while (start < end && isspace((unsigned char)s->data[start])) start++;
    while (end > start && isspace((unsigned char)s->data[end - 1])) end--;
    return str_alloc_copy(s->data + start, end - start);
}

JavStr *jav_rt_str_replace(JavStr *s, JavStr *old_sub, JavStr *new_sub) {
    if (!s || !old_sub || !new_sub) return jav_rt_str_from_cstr("");
    if (old_sub->length == 0) return jav_rt_str_retain(s);
    size_t cap = (size_t)s->length + 16, len = 0;
    char *buf = (char *)rt_malloc(cap);
    const char *p = s->data;
    const char *found;
    while ((found = strstr(p, old_sub->data)) != NULL) {
        sb_append(&buf, &len, &cap, p, (size_t)(found - p));
        sb_append(&buf, &len, &cap, new_sub->data, (size_t)new_sub->length);
        p = found + old_sub->length;
    }
    sb_append(&buf, &len, &cap, p, strlen(p));
    buf[len] = '\0';
    JavStr *res = str_alloc_copy(buf, (int64_t)len);
    free(buf);
    return res;
}

JavList *jav_rt_str_split(JavStr *s, JavStr *sep) {
    JavList *out = jav_rt_list_new(4);
    if (!s) return out;
    if (!sep || sep->length == 0) {
        JavStr *copy = jav_rt_str_from_len(s->data, s->length);
        jav_rt_list_append(out, (int64_t)(uintptr_t)copy, JAV_TAG_STR);
        jav_rt_str_release(copy);
        return out;
    }
    const char *p = s->data;
    const char *found;
    while ((found = strstr(p, sep->data)) != NULL) {
        JavStr *part = str_alloc_copy(p, (int64_t)(found - p));
        jav_rt_list_append(out, (int64_t)(uintptr_t)part, JAV_TAG_STR);
        jav_rt_str_release(part);
        p = found + sep->length;
    }
    JavStr *last = str_alloc_copy(p, (int64_t)strlen(p));
    jav_rt_list_append(out, (int64_t)(uintptr_t)last, JAV_TAG_STR);
    jav_rt_str_release(last);
    return out;
}

JavStr *jav_rt_str_join(JavList *items, JavStr *sep) {
    if (!items || items->length == 0) return str_alloc_copy("", 0);
    const char *sep_data = sep ? sep->data : "";
    size_t sep_len = sep ? (size_t)sep->length : 0;
    size_t cap = 64, len = 0;
    char *buf = (char *)rt_malloc(cap);
    for (int64_t i = 0; i < items->length; i++) {
        if (i > 0 && sep_len > 0) sb_append(&buf, &len, &cap, sep_data, sep_len);
        JavStr *part = jav_rt_format_value(items->items[i].bits, items->items[i].tag, 0);
        sb_append(&buf, &len, &cap, part->data, (size_t)part->length);
        jav_rt_str_release(part);
    }
    buf[len] = '\0';
    JavStr *res = str_alloc_copy(buf, (int64_t)len);
    free(buf);
    return res;
}

/* ---------- Lists (GC-tracked) ---------- */

JavList *jav_rt_list_new(int64_t capacity) {
    int64_t cap = capacity > 4 ? capacity : 4;
    JavList *list = (JavList *)rt_malloc(sizeof(JavList));
    gc_track(&list->gc, JAV_TAG_LIST);
    list->length = 0;
    list->capacity = cap;
    list->items = (JavBox *)rt_calloc((size_t)cap, sizeof(JavBox));
    record_alloc(JAV_TAG_LIST);
    return list;
}

JavList *jav_rt_list_retain(JavList *list) {
    if (!list) return list;
    int64_t rc = jav_rc_load(&list->gc.refcount);
    if (rc == JAV_IMMORTAL_REF || list->gc.gc_state == GC_STATE_DYING) return list;
    if (rc <= 0) jav_rt_panic("Use-after-free detected on list retain.", "<native>", 0);
    jav_rc_inc(&list->gc.refcount);
    return list;
}

void jav_rt_list_release(JavList *list) {
    if (!list) return;
    int64_t rc = jav_rc_load(&list->gc.refcount);
    if (rc == JAV_IMMORTAL_REF || list->gc.gc_state == GC_STATE_DYING) return;
    if (rc <= 0) jav_rt_panic("Double-free detected on list release.", "<native>", 0);
    if (jav_rc_dec(&list->gc.refcount) == 0) {
        list->gc.gc_state = GC_STATE_DYING;
        gc_untrack(&list->gc);
        for (int64_t i = 0; i < list->length; i++) {
            jav_rt_release_val(list->items[i].bits, list->items[i].tag);
        }
        free(list->items);
        free(list);
        record_free(JAV_TAG_LIST);
    }
}

void jav_rt_list_append(JavList *list, int64_t bits, int64_t tag) {
    if (!list) return;
    if (list->length >= list->capacity) {
        list->capacity *= 2;
        list->items = (JavBox *)rt_realloc(list->items, sizeof(JavBox) * (size_t)list->capacity);
    }
    jav_rt_retain_val(bits, tag);
    list->items[list->length].bits = bits;
    list->items[list->length].tag = tag;
    list->length++;
}

int64_t jav_rt_list_pop(JavList *list, int64_t expected_tag, const char *filename, int64_t line) {
    (void)expected_tag;
    if (!list || list->length == 0) {
        jav_rt_panic_typed("IndexError", "Cannot remove an item from an empty list.", filename, line);
        return 0;
    }
    list->length--;
    return list->items[list->length].bits;
}

int64_t jav_rt_list_len(JavList *list) { return list ? list->length : 0; }

int64_t jav_rt_list_get(JavList *list, int64_t index, int64_t expected_tag, const char *filename, int64_t line) {
    if (!list) { jav_rt_panic_typed("IndexError", "List is empty.", filename, line); return 0; }
    int64_t idx = index < 0 ? list->length + index : index;
    if (idx < 0 || idx >= list->length) {
        char buf[128];
        snprintf(buf, sizeof(buf), "Index %lld is out of range for length %lld.", (long long)index, (long long)list->length);
        jav_rt_panic_typed("IndexError", buf, filename, line);
        return 0;
    }
    JavBox item = list->items[idx];
    if (expected_tag == JAV_TAG_F64 && item.tag == JAV_TAG_I64) {
        return f64_to_bits((double)item.bits);
    }
    jav_rt_retain_val(item.bits, item.tag);
    return item.bits;
}

void jav_rt_list_set(JavList *list, int64_t index, int64_t bits, int64_t tag, const char *filename, int64_t line) {
    if (!list) { jav_rt_panic_typed("IndexError", "List is empty.", filename, line); return; }
    int64_t idx = index < 0 ? list->length + index : index;
    if (idx < 0 || idx >= list->length) {
        char buf[128];
        snprintf(buf, sizeof(buf), "List index %lld is out of range for length %lld.", (long long)index, (long long)list->length);
        jav_rt_panic_typed("IndexError", buf, filename, line);
        return;
    }
    jav_rt_retain_val(bits, tag);
    jav_rt_release_val(list->items[idx].bits, list->items[idx].tag);
    list->items[idx].bits = bits;
    list->items[idx].tag = tag;
}

static int box_equals(JavBox a, JavBox b) {
    if (a.tag == JAV_TAG_BOOL || b.tag == JAV_TAG_BOOL) return a.tag == b.tag && a.bits == b.bits;
    if (a.tag == b.tag) {
        if (a.tag == JAV_TAG_STR) return (int)jav_rt_str_eq((JavStr *)(uintptr_t)a.bits, (JavStr *)(uintptr_t)b.bits);
        if (a.tag == JAV_TAG_F64) return bits_to_f64(a.bits) == bits_to_f64(b.bits);
        return a.bits == b.bits;
    }
    if ((a.tag == JAV_TAG_I64 && b.tag == JAV_TAG_F64) || (a.tag == JAV_TAG_F64 && b.tag == JAV_TAG_I64)) {
        double da = a.tag == JAV_TAG_I64 ? (double)a.bits : bits_to_f64(a.bits);
        double db = b.tag == JAV_TAG_I64 ? (double)b.bits : bits_to_f64(b.bits);
        return da == db;
    }
    return 0;
}

int64_t jav_rt_list_contains(JavList *list, int64_t bits, int64_t tag) {
    if (!list) return 0;
    JavBox needle = { tag, bits };
    for (int64_t i = 0; i < list->length; i++) {
        if (box_equals(list->items[i], needle)) return 1;
    }
    return 0;
}

/* ---------- Dictionaries (Open-Addressing FNV-1a, Insertion Order, GC-tracked) ---------- */

static int validate_dict_key(int64_t tag, const char *filename, int64_t line) {
    if (tag == JAV_TAG_NONE || tag == JAV_TAG_BOOL || tag == JAV_TAG_I64 || tag == JAV_TAG_F64 || tag == JAV_TAG_STR) {
        return 1;
    }
    jav_rt_panic_typed("TypeError", "Dictionary key must be text, number, decimal, bool, or nothing.", filename, line);
    return 0;
}

static JavHash fnv1a_bytes(const void *data, size_t len, uint64_t seed) {
    uint64_t h = 14695981039346656037ULL ^ seed;
    const uint8_t *p = (const uint8_t *)data;
    for (size_t i = 0; i < len; i++) { h ^= (uint64_t)p[i]; h *= 1099511628211ULL; }
    return h;
}

static JavHash hash_key(JavBox key) {
    if (key.tag == JAV_TAG_STR) {
        JavStr *s = (JavStr *)(uintptr_t)key.bits;
        return fnv1a_bytes(s->data, (size_t)s->length, 0x517cc1b727220a95ULL);
    }
    if (key.tag == JAV_TAG_BOOL) return fnv1a_bytes(&key.bits, sizeof(int64_t), 0x9e3779b97f4a7c15ULL);
    if (key.tag == JAV_TAG_F64) {
        double d = bits_to_f64(key.bits);
        if (d == 0.0) d = 0.0;
        int64_t norm = f64_to_bits(d);
        return fnv1a_bytes(&norm, sizeof(int64_t), 0x243f6a8885a308d3ULL);
    }
    return fnv1a_bytes(&key.bits, sizeof(int64_t), (uint64_t)key.tag * 0xbf58476d1ce4e5b9ULL);
}

static int64_t next_pow2(int64_t n) { int64_t cap = 8; while (cap < n) cap *= 2; return cap; }

static int64_t dict_find_slot(JavDictEntry *entries, int64_t capacity, JavBox key, JavHash h) {
    int64_t mask = capacity - 1;
    int64_t idx = (int64_t)(h & (uint64_t)mask);
    int64_t first_tombstone = -1;
    while (1) {
        JavDictEntry *e = &entries[idx];
        if (e->state == JAV_ENTRY_EMPTY) return first_tombstone >= 0 ? first_tombstone : idx;
        if (e->state == JAV_ENTRY_TOMBSTONE) {
            if (first_tombstone < 0) first_tombstone = idx;
        } else if (e->hash == h && box_equals(e->key, key)) {
            return idx;
        }
        idx = (idx + 1) & mask;
    }
}

static void dict_resize(JavDict *dict, int64_t new_cap) {
    JavDictEntry *new_entries = (JavDictEntry *)rt_calloc((size_t)new_cap, sizeof(JavDictEntry));
    int64_t new_head = -1, new_tail = -1;
    for (int64_t old_idx = dict->head; old_idx >= 0; old_idx = dict->entries[old_idx].next) {
        if (dict->entries[old_idx].state != JAV_ENTRY_OCCUPIED) continue;
        JavDictEntry src = dict->entries[old_idx];
        int64_t slot = dict_find_slot(new_entries, new_cap, src.key, src.hash);
        new_entries[slot].state = JAV_ENTRY_OCCUPIED;
        new_entries[slot].hash = src.hash;
        new_entries[slot].key = src.key;
        new_entries[slot].value = src.value;
        new_entries[slot].prev = new_tail;
        new_entries[slot].next = -1;
        if (new_tail >= 0) new_entries[new_tail].next = slot;
        else new_head = slot;
        new_tail = slot;
    }
    free(dict->entries);
    dict->entries = new_entries;
    dict->capacity = new_cap;
    dict->head = new_head;
    dict->tail = new_tail;
    dict->tombstones = 0;
}

JavDict *jav_rt_dict_new(int64_t capacity) {
    int64_t cap = next_pow2(capacity > 8 ? capacity * 2 : 8);
    JavDict *dict = (JavDict *)rt_malloc(sizeof(JavDict));
    gc_track(&dict->gc, JAV_TAG_DICT);
    dict->length = 0;
    dict->tombstones = 0;
    dict->capacity = cap;
    dict->head = -1;
    dict->tail = -1;
    dict->entries = (JavDictEntry *)rt_calloc((size_t)cap, sizeof(JavDictEntry));
    record_alloc(JAV_TAG_DICT);
    return dict;
}

JavDict *jav_rt_dict_retain(JavDict *dict) {
    if (!dict) return dict;
    int64_t rc = jav_rc_load(&dict->gc.refcount);
    if (rc == JAV_IMMORTAL_REF || dict->gc.gc_state == GC_STATE_DYING) return dict;
    if (rc <= 0) jav_rt_panic("Use-after-free detected on dict retain.", "<native>", 0);
    jav_rc_inc(&dict->gc.refcount);
    return dict;
}

void jav_rt_dict_release(JavDict *dict) {
    if (!dict) return;
    int64_t rc = jav_rc_load(&dict->gc.refcount);
    if (rc == JAV_IMMORTAL_REF || dict->gc.gc_state == GC_STATE_DYING) return;
    if (rc <= 0) jav_rt_panic("Double-free detected on dict release.", "<native>", 0);
    if (jav_rc_dec(&dict->gc.refcount) == 0) {
        dict->gc.gc_state = GC_STATE_DYING;
        gc_untrack(&dict->gc);
        jav_rt_dict_clear(dict);
        free(dict->entries);
        free(dict);
        record_free(JAV_TAG_DICT);
    }
}

void jav_rt_dict_set(JavDict *dict, int64_t key_bits, int64_t key_tag, int64_t val_bits, int64_t val_tag, const char *filename, int64_t line) {
    if (!dict || !validate_dict_key(key_tag, filename, line)) return;
    if ((dict->length + dict->tombstones + 1) * 10 >= dict->capacity * 7) {
        int64_t new_cap = (dict->length * 2 >= dict->capacity) ? dict->capacity * 2 : dict->capacity;
        dict_resize(dict, new_cap);
    }
    JavBox key = { key_tag, key_bits };
    JavHash h = hash_key(key);
    int64_t slot = dict_find_slot(dict->entries, dict->capacity, key, h);
    JavDictEntry *e = &dict->entries[slot];
    if (e->state == JAV_ENTRY_OCCUPIED) {
        jav_rt_retain_val(val_bits, val_tag);
        jav_rt_release_val(e->value.bits, e->value.tag);
        e->value.bits = val_bits;
        e->value.tag = val_tag;
    } else {
        if (e->state == JAV_ENTRY_TOMBSTONE) dict->tombstones--;
        jav_rt_retain_val(key_bits, key_tag);
        jav_rt_retain_val(val_bits, val_tag);
        e->state = JAV_ENTRY_OCCUPIED;
        e->hash = h;
        e->key = key;
        e->value.bits = val_bits;
        e->value.tag = val_tag;
        e->prev = dict->tail;
        e->next = -1;
        if (dict->tail >= 0) dict->entries[dict->tail].next = slot;
        else dict->head = slot;
        dict->tail = slot;
        dict->length++;
    }
}

int64_t jav_rt_dict_get(JavDict *dict, int64_t key_bits, int64_t key_tag, int64_t expected_tag, const char *filename, int64_t line) {
    if (!dict || !validate_dict_key(key_tag, filename, line)) return 0;
    JavBox key = { key_tag, key_bits };
    JavHash h = hash_key(key);
    int64_t slot = dict_find_slot(dict->entries, dict->capacity, key, h);
    JavDictEntry *e = &dict->entries[slot];
    if (e->state != JAV_ENTRY_OCCUPIED) {
        JavStr *ks = jav_rt_format_value(key_bits, key_tag, 0);
        char buf[256];
        snprintf(buf, sizeof(buf), "Key not found in dictionary: %s", ks->data);
        jav_rt_str_release(ks);
        jav_rt_panic_typed("KeyError", buf, filename, line);
        return 0;
    }
    if (expected_tag == JAV_TAG_F64 && e->value.tag == JAV_TAG_I64) return f64_to_bits((double)e->value.bits);
    jav_rt_retain_val(e->value.bits, e->value.tag);
    return e->value.bits;
}

int64_t jav_rt_dict_contains(JavDict *dict, int64_t key_bits, int64_t key_tag, const char *filename, int64_t line) {
    if (!dict || !validate_dict_key(key_tag, filename, line)) return 0;
    JavBox key = { key_tag, key_bits };
    JavHash h = hash_key(key);
    int64_t slot = dict_find_slot(dict->entries, dict->capacity, key, h);
    return dict->entries[slot].state == JAV_ENTRY_OCCUPIED ? 1 : 0;
}

int64_t jav_rt_dict_remove(JavDict *dict, int64_t key_bits, int64_t key_tag, const char *filename, int64_t line) {
    if (!dict || !validate_dict_key(key_tag, filename, line)) return 0;
    JavBox key = { key_tag, key_bits };
    JavHash h = hash_key(key);
    int64_t slot = dict_find_slot(dict->entries, dict->capacity, key, h);
    JavDictEntry *e = &dict->entries[slot];
    if (e->state != JAV_ENTRY_OCCUPIED) return 0;
    int64_t prev_idx = e->prev, next_idx = e->next;
    if (prev_idx >= 0) dict->entries[prev_idx].next = next_idx;
    else dict->head = next_idx;
    if (next_idx >= 0) dict->entries[next_idx].prev = prev_idx;
    else dict->tail = prev_idx;
    jav_rt_release_val(e->key.bits, e->key.tag);
    jav_rt_release_val(e->value.bits, e->value.tag);
    e->state = JAV_ENTRY_TOMBSTONE;
    e->key.bits = 0; e->key.tag = JAV_TAG_NONE;
    e->value.bits = 0; e->value.tag = JAV_TAG_NONE;
    e->prev = -1; e->next = -1;
    dict->length--;
    dict->tombstones++;
    return 1;
}

void jav_rt_dict_clear(JavDict *dict) {
    if (!dict) return;
    for (int64_t i = 0; i < dict->capacity; i++) {
        if (dict->entries[i].state == JAV_ENTRY_OCCUPIED) {
            jav_rt_release_val(dict->entries[i].key.bits, dict->entries[i].key.tag);
            jav_rt_release_val(dict->entries[i].value.bits, dict->entries[i].value.tag);
        }
        dict->entries[i].state = JAV_ENTRY_EMPTY;
        dict->entries[i].key.bits = 0; dict->entries[i].key.tag = JAV_TAG_NONE;
        dict->entries[i].value.bits = 0; dict->entries[i].value.tag = JAV_TAG_NONE;
        dict->entries[i].prev = -1; dict->entries[i].next = -1;
    }
    dict->length = 0;
    dict->tombstones = 0;
    dict->head = -1;
    dict->tail = -1;
}

int64_t jav_rt_dict_len(JavDict *dict) { return dict ? dict->length : 0; }

JavList *jav_rt_dict_keys(JavDict *dict) {
    JavList *out = jav_rt_list_new(dict ? dict->length : 0);
    if (!dict) return out;
    for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
        if (dict->entries[idx].state == JAV_ENTRY_OCCUPIED) {
            jav_rt_list_append(out, dict->entries[idx].key.bits, dict->entries[idx].key.tag);
        }
    }
    return out;
}

JavList *jav_rt_dict_values(JavDict *dict) {
    JavList *out = jav_rt_list_new(dict ? dict->length : 0);
    if (!dict) return out;
    for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
        if (dict->entries[idx].state == JAV_ENTRY_OCCUPIED) {
            jav_rt_list_append(out, dict->entries[idx].value.bits, dict->entries[idx].value.tag);
        }
    }
    return out;
}

/* ---------- Mutable Cells & Closures (GC-tracked) ---------- */

JavCell *jav_rt_cell_new(int64_t bits, int64_t tag) {
    JavCell *cell = (JavCell *)rt_malloc(sizeof(JavCell));
    gc_track(&cell->gc, JAV_TAG_CELL);
    jav_rt_retain_val(bits, tag);
    cell->value.bits = bits;
    cell->value.tag = tag;
    record_alloc(JAV_TAG_CELL);
    return cell;
}

JavCell *jav_rt_cell_retain(JavCell *cell) {
    if (!cell || cell->gc.gc_state == GC_STATE_DYING) return cell;
    if (jav_rc_load(&cell->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on cell retain.", "<native>", 0);
    jav_rc_inc(&cell->gc.refcount);
    return cell;
}

void jav_rt_cell_release(JavCell *cell) {
    if (!cell || cell->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&cell->gc.refcount) <= 0) jav_rt_panic("Double-free detected on cell release.", "<native>", 0);
    if (jav_rc_dec(&cell->gc.refcount) == 0) {
        cell->gc.gc_state = GC_STATE_DYING;
        gc_untrack(&cell->gc);
        jav_rt_release_val(cell->value.bits, cell->value.tag);
        free(cell);
        record_free(JAV_TAG_CELL);
    }
}

void jav_rt_cell_set(JavCell *cell, int64_t bits, int64_t tag) {
    if (!cell) return;
    jav_rt_retain_val(bits, tag);
    jav_rt_release_val(cell->value.bits, cell->value.tag);
    cell->value.bits = bits;
    cell->value.tag = tag;
}

int64_t jav_rt_cell_get(JavCell *cell) {
    if (!cell) return 0;
    jav_rt_retain_val(cell->value.bits, cell->value.tag);
    return cell->value.bits;
}

JavClosure *jav_rt_closure_new(void *fn_ptr, int64_t env_len) {
    JavClosure *cl = (JavClosure *)rt_malloc(sizeof(JavClosure));
    gc_track(&cl->gc, JAV_TAG_CLOSURE);
    cl->fn_ptr = fn_ptr;
    cl->env_len = env_len > 0 ? env_len : 0;
    cl->env = cl->env_len > 0 ? (JavBox *)rt_calloc((size_t)cl->env_len, sizeof(JavBox)) : NULL;
    record_alloc(JAV_TAG_CLOSURE);
    return cl;
}

JavClosure *jav_rt_closure_retain(JavClosure *cl) {
    if (!cl || cl->gc.gc_state == GC_STATE_DYING) return cl;
    if (jav_rc_load(&cl->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on closure retain.", "<native>", 0);
    jav_rc_inc(&cl->gc.refcount);
    return cl;
}

void jav_rt_closure_release(JavClosure *cl) {
    if (!cl || cl->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&cl->gc.refcount) <= 0) jav_rt_panic("Double-free detected on closure release.", "<native>", 0);
    if (jav_rc_dec(&cl->gc.refcount) == 0) {
        cl->gc.gc_state = GC_STATE_DYING;
        gc_untrack(&cl->gc);
        for (int64_t i = 0; i < cl->env_len; i++) {
            jav_rt_release_val(cl->env[i].bits, cl->env[i].tag);
        }
        free(cl->env);
        free(cl);
        record_free(JAV_TAG_CLOSURE);
    }
}

void jav_rt_closure_set_env(JavClosure *cl, int64_t index, int64_t bits, int64_t tag) {
    if (!cl || index < 0 || index >= cl->env_len) return;
    jav_rt_retain_val(bits, tag);
    jav_rt_release_val(cl->env[index].bits, cl->env[index].tag);
    cl->env[index].bits = bits;
    cl->env[index].tag = tag;
}

int64_t jav_rt_closure_get_env(JavClosure *cl, int64_t index) {
    if (!cl || index < 0 || index >= cl->env_len) return 0;
    jav_rt_retain_val(cl->env[index].bits, cl->env[index].tag);
    return cl->env[index].bits;
}

void *jav_rt_closure_fn_ptr(JavClosure *cl) { return cl ? cl->fn_ptr : NULL; }

/* ---------- Bacon-Rajan Trial-Deletion Cycle Garbage Collector ---------- */

static JavGCHeader *box_as_gc(JavBox b) {
    if (b.bits == 0) return NULL;
    if (b.tag == JAV_TAG_LIST || b.tag == JAV_TAG_DICT || b.tag == JAV_TAG_CLOSURE ||
        b.tag == JAV_TAG_CELL || b.tag == JAV_TAG_TASK || b.tag == JAV_TAG_CHANNEL ||
        b.tag == JAV_TAG_MUTEX || b.tag == JAV_TAG_SEM || b.tag == JAV_TAG_PTR ||
        b.tag == JAV_TAG_FFI_LIB || b.tag == JAV_TAG_FFI_FN) {
        return (JavGCHeader *)(uintptr_t)b.bits;
    }
    return NULL;
}

typedef void (*gc_visit_fn)(JavGCHeader *child, void *ctx);

static void gc_visit_children(JavGCHeader *hdr, gc_visit_fn fn, void *ctx) {
    if (hdr->gc_kind == JAV_TAG_LIST) {
        JavList *list = (JavList *)hdr;
        for (int64_t i = 0; i < list->length; i++) {
            JavGCHeader *c = box_as_gc(list->items[i]);
            if (c) fn(c, ctx);
        }
    } else if (hdr->gc_kind == JAV_TAG_DICT) {
        JavDict *dict = (JavDict *)hdr;
        for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
            if (dict->entries[idx].state != JAV_ENTRY_OCCUPIED) continue;
            JavGCHeader *cv = box_as_gc(dict->entries[idx].value);
            if (cv) fn(cv, ctx);
        }
    } else if (hdr->gc_kind == JAV_TAG_CLOSURE) {
        JavClosure *cl = (JavClosure *)hdr;
        for (int64_t i = 0; i < cl->env_len; i++) {
            JavGCHeader *ce = box_as_gc(cl->env[i]);
            if (ce) fn(ce, ctx);
        }
    } else if (hdr->gc_kind == JAV_TAG_CELL) {
        JavCell *cell = (JavCell *)hdr;
        JavGCHeader *cv = box_as_gc(cell->value);
        if (cv) fn(cv, ctx);
    } else if (hdr->gc_kind == JAV_TAG_TASK) {
        JavTask *task = (JavTask *)hdr;
        JavGCHeader *cr = box_as_gc(task->result);
        if (cr) fn(cr, ctx);
        if (task->frame) fn(&task->frame->gc, ctx);
        if (task->wait_task) fn(&task->wait_task->gc, ctx);
    } else if (hdr->gc_kind == JAV_TAG_CHANNEL) {
        JavChannel *ch = (JavChannel *)hdr;
        for (int64_t i = 0; i < ch->buf_len; i++) {
            JavGCHeader *cb = box_as_gc(ch->buf[i]);
            if (cb) fn(cb, ctx);
        }
        for (int64_t i = 0; i < ch->send_len; i++) {
            JavGCHeader *cv = box_as_gc(ch->send_waiters[i].value);
            if (cv) fn(cv, ctx);
            if (ch->send_waiters[i].task) fn(&ch->send_waiters[i].task->gc, ctx);
        }
        for (int64_t i = 0; i < ch->recv_len; i++) {
            if (ch->recv_waiters[i]) fn(&ch->recv_waiters[i]->gc, ctx);
        }
    } else if (hdr->gc_kind == JAV_TAG_MUTEX) {
        JavMutex *m = (JavMutex *)hdr;
        for (int64_t i = 0; i < m->wait_len; i++) {
            if (m->waiters[i]) fn(&m->waiters[i]->gc, ctx);
        }
    } else if (hdr->gc_kind == JAV_TAG_SEM) {
        JavSemaphore *s = (JavSemaphore *)hdr;
        for (int64_t i = 0; i < s->wait_len; i++) {
            if (s->waiters[i]) fn(&s->waiters[i]->gc, ctx);
        }
    } else if (hdr->gc_kind == JAV_TAG_FFI_FN) {
        JavFfiFn *ff = (JavFfiFn *)hdr;
        if (ff->lib) fn(&ff->lib->gc, ctx);
    }
}

static void gc_subtract_cb(JavGCHeader *child, void *ctx) {
    (void)ctx;
    if (child->gc_state != GC_STATE_DYING) child->gc_refs--;
}

typedef struct GCMarkQueue {
    JavGCHeader **items;
    int64_t len;
    int64_t cap;
} GCMarkQueue;

static void gc_mark_cb(JavGCHeader *child, void *ctx) {
    GCMarkQueue *q = (GCMarkQueue *)ctx;
    if (child->gc_state == GC_STATE_NORMAL) {
        child->gc_state = GC_STATE_LIVE;
        if (q->len >= q->cap) {
            q->cap *= 2;
            q->items = (JavGCHeader **)rt_realloc(q->items, sizeof(JavGCHeader *) * (size_t)q->cap);
        }
        q->items[q->len++] = child;
    }
}

int64_t jav_rt_gc_collect(void) {
    /* Owner-thread safe GC contract: never collect while worker threads are active
     * (prevents reclaiming objects referenced on another thread's native stack). */
    if (__atomic_load_n(&g_active_workers, __ATOMIC_ACQUIRE) > 0) {
        __atomic_add_fetch(&g_gc_deferred, 1, __ATOMIC_RELAXED);
        return 0;
    }
    pthread_mutex_lock(&g_gc_lock);
    if (!g_gc_enabled || g_gc_in_progress || g_gc_candidates == 0) {
        pthread_mutex_unlock(&g_gc_lock);
        return 0;
    }
    g_gc_in_progress = 1;
    double t0 = now_ms();

    /* Pass 1: copy refcount -> gc_refs and trial-subtract internal candidate edges */
    for (JavGCHeader *h = g_gc_head; h; h = h->gc_next) {
        h->gc_refs = h->refcount;
        h->gc_state = GC_STATE_NORMAL;
    }
    for (JavGCHeader *h = g_gc_head; h; h = h->gc_next) {
        gc_visit_children(h, gc_subtract_cb, NULL);
    }

    /* Pass 2: BFS-mark all candidates with external references (gc_refs > 0) as LIVE */
    GCMarkQueue q = { (JavGCHeader **)rt_malloc(sizeof(JavGCHeader *) * 64), 0, 64 };
    for (JavGCHeader *h = g_gc_head; h; h = h->gc_next) {
        if (h->gc_refs > 0 && h->gc_state == GC_STATE_NORMAL) {
            h->gc_state = GC_STATE_LIVE;
            if (q.len >= q.cap) {
                q.cap *= 2;
                q.items = (JavGCHeader **)rt_realloc(q.items, sizeof(JavGCHeader *) * (size_t)q.cap);
            }
            q.items[q.len++] = h;
        }
    }
    for (int64_t i = 0; i < q.len; i++) {
        gc_visit_children(q.items[i], gc_mark_cb, &q);
    }
    free(q.items);

    /* Pass 3: collect unreachable cyclic garbage safely */
    int64_t garbage_count = 0;
    JavGCHeader **garbage = NULL;
    for (JavGCHeader *h = g_gc_head; h; h = h->gc_next) {
        if (h->gc_state == GC_STATE_NORMAL) garbage_count++;
    }

    if (garbage_count > 0) {
        garbage = (JavGCHeader **)rt_malloc(sizeof(JavGCHeader *) * (size_t)garbage_count);
        int64_t gi = 0;
        for (JavGCHeader *h = g_gc_head; h; h = h->gc_next) {
            if (h->gc_state == GC_STATE_NORMAL) {
                h->gc_state = GC_STATE_DYING;
                garbage[gi++] = h;
            }
        }
        /* Untrack all dying objects before releasing any non-cyclic leaf references (e.g. JavStr) */
        for (int64_t i = 0; i < garbage_count; i++) {
            gc_untrack_locked(garbage[i]);
        }
        /* Release non-dying children (strings) safely; dying cycles are skipped via GC_STATE_DYING */
        for (int64_t i = 0; i < garbage_count; i++) {
            JavGCHeader *h = garbage[i];
            if (h->gc_kind == JAV_TAG_LIST) {
                JavList *list = (JavList *)h;
                for (int64_t k = 0; k < list->length; k++) {
                    if (list->items[k].tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)list->items[k].bits);
                }
                free(list->items);
                free(list);
                record_free(JAV_TAG_LIST);
            } else if (h->gc_kind == JAV_TAG_DICT) {
                JavDict *dict = (JavDict *)h;
                for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
                    if (dict->entries[idx].state != JAV_ENTRY_OCCUPIED) continue;
                    if (dict->entries[idx].key.tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)dict->entries[idx].key.bits);
                    if (dict->entries[idx].value.tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)dict->entries[idx].value.bits);
                }
                free(dict->entries);
                free(dict);
                record_free(JAV_TAG_DICT);
            } else if (h->gc_kind == JAV_TAG_CLOSURE) {
                JavClosure *cl = (JavClosure *)h;
                for (int64_t k = 0; k < cl->env_len; k++) {
                    if (cl->env[k].tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)cl->env[k].bits);
                }
                free(cl->env);
                free(cl);
                record_free(JAV_TAG_CLOSURE);
            } else if (h->gc_kind == JAV_TAG_CELL) {
                JavCell *cell = (JavCell *)h;
                if (cell->value.tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)cell->value.bits);
                free(cell);
                record_free(JAV_TAG_CELL);
            } else if (h->gc_kind == JAV_TAG_TASK) {
                JavTask *task = (JavTask *)h;
                if (task->cleanup_fn && task->user_ctx) { task->cleanup_fn(task->user_ctx); task->user_ctx = NULL; }
                if (task->result.tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)task->result.bits);
                if (task->exc_type) jav_rt_str_release(task->exc_type);
                if (task->exc_msg) jav_rt_str_release(task->exc_msg);
                free(task);
                record_free(JAV_TAG_TASK);
            } else if (h->gc_kind == JAV_TAG_CHANNEL) {
                JavChannel *ch = (JavChannel *)h;
                for (int64_t k = 0; k < ch->buf_len; k++) {
                    if (ch->buf[k].tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)ch->buf[k].bits);
                }
                for (int64_t k = 0; k < ch->send_len; k++) {
                    if (ch->send_waiters[k].value.tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)ch->send_waiters[k].value.bits);
                }
                free(ch->buf);
                free(ch->send_waiters);
                free(ch->recv_waiters);
                free(ch);
                record_free(JAV_TAG_CHANNEL);
            } else if (h->gc_kind == JAV_TAG_MUTEX) {
                JavMutex *m = (JavMutex *)h;
                free(m->waiters);
                free(m);
                record_free(JAV_TAG_MUTEX);
            } else if (h->gc_kind == JAV_TAG_SEM) {
                JavSemaphore *s = (JavSemaphore *)h;
                free(s->waiters);
                free(s);
                record_free(JAV_TAG_SEM);
            } else if (h->gc_kind == JAV_TAG_PTR) {
                JavPtr *p = (JavPtr *)h;
                if (p->ownership == JAV_PTR_OWNED && !p->freed && p->addr) {
                    free(p->addr);
                    p->addr = NULL;
                    p->freed = 1;
                }
                free(p);
                record_free(JAV_TAG_PTR);
            } else if (h->gc_kind == JAV_TAG_FFI_LIB) {
                JavFfiLib *lib = (JavFfiLib *)h;
                if (lib->handle && !lib->closed) jav_rt_ffi_close(lib);
                if (lib->path) jav_rt_str_release(lib->path);
                free(lib);
                record_free(JAV_TAG_FFI_LIB);
            } else if (h->gc_kind == JAV_TAG_FFI_FN) {
                JavFfiFn *ff = (JavFfiFn *)h;
                if (ff->name) jav_rt_str_release(ff->name);
                free(ff);
                record_free(JAV_TAG_FFI_FN);
            }
        }
        free(garbage);
    }

    /* Reset surviving live candidates to NORMAL */
    for (JavGCHeader *h = g_gc_head; h; h = h->gc_next) {
        h->gc_state = GC_STATE_NORMAL;
        h->gc_refs = 0;
    }

    double elapsed = now_ms() - t0;
    g_gc_cycles++;
    g_gc_collected += garbage_count;
    g_gc_last_ms = elapsed;
    g_gc_total_ms += elapsed;
    g_gc_in_progress = 0;
    pthread_mutex_unlock(&g_gc_lock);
    return garbage_count;
}

JavGCStats jav_rt_gc_stats(void) {
    pthread_mutex_lock(&g_gc_lock);
    JavGCStats st = {
        g_gc_enabled,
        g_gc_cycles,
        g_gc_candidates,
        g_gc_collected,
        g_gc_last_ms,
        g_gc_total_ms,
    };
    pthread_mutex_unlock(&g_gc_lock);
    return st;
}

void jav_rt_gc_enable(void)  { pthread_mutex_lock(&g_gc_lock); g_gc_enabled = 1; pthread_mutex_unlock(&g_gc_lock); }
void jav_rt_gc_disable(void) { pthread_mutex_lock(&g_gc_lock); g_gc_enabled = 0; pthread_mutex_unlock(&g_gc_lock); }

/* ---------- Native Atomic 64-bit Integer (seq_cst, Sendable) ---------- */

struct JavAtomicI64 {
    int64_t refcount;
    int64_t value;
};

JavAtomicI64 *jav_rt_atomic_i64_new(int64_t initial) {
    JavAtomicI64 *a = (JavAtomicI64 *)rt_malloc(sizeof(JavAtomicI64));
    a->refcount = 1;
    __atomic_store_n(&a->value, initial, __ATOMIC_SEQ_CST);
    record_alloc(JAV_TAG_ATOMIC_I64);
    return a;
}

JavAtomicI64 *jav_rt_atomic_i64_retain(JavAtomicI64 *a) {
    if (!a) return NULL;
    if (jav_rc_load(&a->refcount) <= 0) jav_rt_panic("Use-after-free detected on atomic_i64 retain.", "<native>", 0);
    jav_rc_inc(&a->refcount);
    return a;
}

void jav_rt_atomic_i64_release(JavAtomicI64 *a) {
    if (!a) return;
    if (jav_rc_load(&a->refcount) <= 0) jav_rt_panic("Double-free detected on atomic_i64 release.", "<native>", 0);
    if (jav_rc_dec(&a->refcount) == 0) {
        free(a);
        record_free(JAV_TAG_ATOMIC_I64);
    }
}

int64_t jav_rt_atomic_i64_load(JavAtomicI64 *a) {
    if (!a) return 0;
    return __atomic_load_n(&a->value, __ATOMIC_SEQ_CST);
}

int64_t jav_rt_atomic_i64_store(JavAtomicI64 *a, int64_t val) {
    if (!a) return 0;
    __atomic_store_n(&a->value, val, __ATOMIC_SEQ_CST);
    return val;
}

int64_t jav_rt_atomic_i64_exchange(JavAtomicI64 *a, int64_t val) {
    if (!a) return 0;
    return __atomic_exchange_n(&a->value, val, __ATOMIC_SEQ_CST);
}

int64_t jav_rt_atomic_i64_cas(JavAtomicI64 *a, int64_t expected, int64_t desired) {
    if (!a) return 0;
    int64_t exp = expected;
    return __atomic_compare_exchange_n(&a->value, &exp, desired, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST) ? 1 : 0;
}

int64_t jav_rt_atomic_i64_add(JavAtomicI64 *a, int64_t delta) {
    if (!a) return 0;
    return __atomic_add_fetch(&a->value, delta, __ATOMIC_SEQ_CST);
}

int64_t jav_rt_atomic_i64_sub(JavAtomicI64 *a, int64_t delta) {
    if (!a) return 0;
    return __atomic_sub_fetch(&a->value, delta, __ATOMIC_SEQ_CST);
}

/* ---------- Deep Equality & Native Expect Assertions ---------- */

int64_t jav_rt_values_equal(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag) {
    JavBox a = { a_tag, a_bits };
    JavBox b = { b_tag, b_bits };
    if (box_equals(a, b)) return 1;
    if (a_tag == JAV_TAG_LIST && b_tag == JAV_TAG_LIST) {
        JavList *la = (JavList *)(uintptr_t)a_bits;
        JavList *lb = (JavList *)(uintptr_t)b_bits;
        if (!la || !lb || la->length != lb->length) return 0;
        for (int64_t i = 0; i < la->length; i++) {
            if (!jav_rt_values_equal(la->items[i].bits, la->items[i].tag, lb->items[i].bits, lb->items[i].tag)) return 0;
        }
        return 1;
    }
    if (a_tag == JAV_TAG_DICT && b_tag == JAV_TAG_DICT) {
        JavDict *da = (JavDict *)(uintptr_t)a_bits;
        JavDict *db = (JavDict *)(uintptr_t)b_bits;
        if (!da || !db || da->length != db->length) return 0;
        for (int64_t idx = da->head; idx >= 0; idx = da->entries[idx].next) {
            if (da->entries[idx].state != JAV_ENTRY_OCCUPIED) continue;
            JavDictEntry *ea = &da->entries[idx];
            int64_t slot = dict_find_slot(db->entries, db->capacity, ea->key, ea->hash);
            if (db->entries[slot].state != JAV_ENTRY_OCCUPIED) return 0;
            if (!jav_rt_values_equal(ea->value.bits, ea->value.tag, db->entries[slot].value.bits, db->entries[slot].value.tag)) return 0;
        }
        return 1;
    }
    return 0;
}

void jav_rt_expect_eq(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag, const char *filename, int64_t line) {
    if (jav_rt_values_equal(a_bits, a_tag, b_bits, b_tag)) return;
    JavStr *sa = jav_rt_format_value(a_bits, a_tag, 1);
    JavStr *sb = jav_rt_format_value(b_bits, b_tag, 1);
    char buf[512];
    snprintf(buf, sizeof(buf), "Expected %s to equal %s.", sa->data, sb->data);
    jav_rt_str_release(sa);
    jav_rt_str_release(sb);
    jav_rt_panic_typed("AssertionError", buf, filename, line);
}

void jav_rt_expect_neq(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag, const char *filename, int64_t line) {
    if (!jav_rt_values_equal(a_bits, a_tag, b_bits, b_tag)) return;
    JavStr *sa = jav_rt_format_value(a_bits, a_tag, 1);
    char buf[512];
    snprintf(buf, sizeof(buf), "Expected %s not to equal itself.", sa->data);
    jav_rt_str_release(sa);
    jav_rt_panic_typed("AssertionError", buf, filename, line);
}

void jav_rt_expect_bool(int64_t val, int64_t expected, const char *filename, int64_t line) {
    int64_t actual = val ? 1 : 0;
    if (actual == (expected ? 1 : 0)) return;
    jav_rt_panic_typed("AssertionError", expected ? "Expected value to be true." : "Expected value to be false.", filename, line);
}

void jav_rt_expect_none(int64_t tag, const char *filename, int64_t line) {
    if (tag == JAV_TAG_NONE) return;
    jav_rt_panic_typed("AssertionError", "Expected value to be nothing.", filename, line);
}

/* ---------- I/O ---------- */

#ifdef __ANDROID__
#include <android/log.h>
extern void jav_android_append_output(const char *data, int64_t len);

static _Thread_local char g_and_line_buf[4096];
static _Thread_local int64_t g_and_line_len = 0;

static void and_buf_append(const char *data, int64_t len) {
    if (!data || len <= 0) return;
    int64_t space = (int64_t)sizeof(g_and_line_buf) - 1 - g_and_line_len;
    if (space > 0) {
        int64_t n = len < space ? len : space;
        memcpy(g_and_line_buf + g_and_line_len, data, (size_t)n);
        g_and_line_len += n;
        g_and_line_buf[g_and_line_len] = '\0';
    }
}

void jav_rt_show_item(int64_t bits, int64_t tag) {
    JavStr *s = jav_rt_format_value(bits, tag, 0);
    and_buf_append(s->data, s->length);
    jav_rt_str_release(s);
}

void jav_rt_show_sep(void) { and_buf_append(" ", 1); }

void jav_rt_show_nl(void) {
    g_and_line_buf[g_and_line_len] = '\0';
    __android_log_print(ANDROID_LOG_INFO, "JAV", "%s", g_and_line_buf);
    jav_android_append_output(g_and_line_buf, g_and_line_len);
    jav_android_append_output("\n", 1);
    g_and_line_len = 0;
    g_and_line_buf[0] = '\0';
}
#else
void jav_rt_show_item(int64_t bits, int64_t tag) {
    JavStr *s = jav_rt_format_value(bits, tag, 0);
    fwrite(s->data, 1, (size_t)s->length, stdout);
    jav_rt_str_release(s);
}

void jav_rt_show_sep(void) { fputc(' ', stdout); }
void jav_rt_show_nl(void)  { fputc('\n', stdout); fflush(stdout); }
#endif

JavStr *jav_rt_ask(JavStr *prompt) {
    if (prompt && prompt->length > 0) {
        fwrite(prompt->data, 1, (size_t)prompt->length, stdout);
        fflush(stdout);
    }
    char buf[4096];
    if (!fgets(buf, sizeof(buf), stdin)) return jav_rt_str_from_cstr("");
    size_t len = strlen(buf);
    while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r')) buf[--len] = '\0';
    return str_alloc_copy(buf, (int64_t)len);
}
