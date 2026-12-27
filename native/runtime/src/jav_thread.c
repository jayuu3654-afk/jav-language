#define _XOPEN_SOURCE 700
#define _DEFAULT_SOURCE
#include "jav_rt.h"

#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/*
 * JAV v1.2.0 Native OS Threading & Synchronization (POSIX pthreads, ABI v7)
 *
 * Distinct from cooperative async/await (`jav_async.c`):
 * - `JavThreadHandle`: real OS thread via `pthread_create` / `pthread_join` / `pthread_detach`.
 * - `JavTMutex`: real `pthread_mutex_t` with owner tracking & double-lock/bad-unlock detection.
 * - `JavTSem`: real mutex + condvar counting semaphore.
 * - `JavTChan`: real mutex + condvar FIFO channel enforcing Sendable-only value transfer.
 *
 * Never silently falls back to running a worker on the main thread if `pthread_create` fails.
 */

static int64_t g_next_tid = 2; /* main thread = 1 */
static _Thread_local int64_t t_tid = 1;

int64_t jav_rt_thread_current_id(void) {
    return t_tid;
}

int64_t jav_rt_is_sendable_tag(int64_t tag) {
    return (
        tag == JAV_TAG_NONE ||
        tag == JAV_TAG_BOOL ||
        tag == JAV_TAG_I64  ||
        tag == JAV_TAG_F64  ||
        tag == JAV_TAG_STR  ||
        tag == JAV_TAG_TMUTEX ||
        tag == JAV_TAG_TSEM   ||
        tag == JAV_TAG_TCHAN  ||
        tag == JAV_TAG_ATOMIC_I64
    ) ? 1 : 0;
}

/* ---------- JavThreadHandle ---------- */

struct JavThreadHandle {
    int64_t refcount;
    pthread_t os_thread;
    pthread_mutex_t lock;
    int64_t tid;
    int started;
    int alive;
    int joined;
    int detached;
    int failed;
    void *fn_ptr;
    int has_arg;
    int64_t arg_bits;
    int64_t arg_tag;
    int64_t ret_tag;
    JavBox result;
    JavStr *exc_type;
    JavStr *exc_msg;
};

static void *jav_thread_trampoline(void *raw) {
    JavThreadHandle *h = (JavThreadHandle *)raw;
    t_tid = h->tid;
    jav_rt_worker_enter();

    int64_t res = 0;
    jav_rt_try_push();
    if (h->has_arg) {
        typedef int64_t (*WorkerFn1)(int64_t);
        res = ((WorkerFn1)h->fn_ptr)(h->arg_bits);
    } else {
        typedef int64_t (*WorkerFn0)(void);
        res = ((WorkerFn0)h->fn_ptr)();
    }

    int64_t had_exc = jav_rt_exc_has();
    JavStr *et = NULL;
    JavStr *em = NULL;
    if (had_exc) {
        et = jav_rt_exc_type();
        em = jav_rt_exc_message();
        jav_rt_exc_clear();
    }
    jav_rt_try_pop();

    /* Tear down worker-local async scheduler & any stray TLS exception state */
    jav_rt_scheduler_shutdown();
    if (jav_rt_exc_has()) jav_rt_exc_clear();

    if (h->has_arg) {
        jav_rt_release_val(h->arg_bits, h->arg_tag);
        h->arg_bits = 0;
        h->arg_tag = JAV_TAG_NONE;
    }

    pthread_mutex_lock(&h->lock);
    if (had_exc) {
        h->failed = 1;
        h->exc_type = et;
        h->exc_msg = em;
    } else if (jav_rt_is_sendable_tag(h->ret_tag)) {
        h->result.bits = res;
        h->result.tag = h->ret_tag;
    } else {
        jav_rt_release_val(res, h->ret_tag);
        h->failed = 1;
        h->exc_type = jav_rt_str_from_cstr("TypeError");
        h->exc_msg = jav_rt_str_from_cstr("Thread worker returned a non-Sendable value.");
    }
    h->alive = 0;
    int was_detached = h->detached;
    pthread_mutex_unlock(&h->lock);

    jav_rt_worker_leave();
    if (was_detached) {
        jav_rt_thread_release(h);
    } else {
        jav_rt_thread_release(h);
    }
    return NULL;
}

static JavThreadHandle *spawn_impl(
    void *fn_ptr,
    int has_arg,
    int64_t arg_bits,
    int64_t arg_tag,
    int64_t ret_tag,
    const char *filename,
    int64_t line
) {
    if (!fn_ptr) {
        jav_rt_panic_typed("RuntimeError", "thread.spawn expects a valid function.", filename, line);
        return NULL;
    }
    if (has_arg && !jav_rt_is_sendable_tag(arg_tag)) {
        jav_rt_panic_typed("TypeError", "Cannot pass non-Sendable value to another OS thread.", filename, line);
        return NULL;
    }

    JavThreadHandle *h = (JavThreadHandle *)calloc(1, sizeof(JavThreadHandle));
    if (!h) {
        fprintf(stderr, "Error: Out of memory allocating thread handle.\n");
        exit(1);
    }
    h->refcount = 2; /* 1 for caller, 1 for worker thread */
    pthread_mutex_init(&h->lock, NULL);
    h->tid = __atomic_add_fetch(&g_next_tid, 1, __ATOMIC_RELAXED);
    h->alive = 1;
    h->fn_ptr = fn_ptr;
    h->has_arg = has_arg;
    if (has_arg) {
        jav_rt_retain_val(arg_bits, arg_tag);
        h->arg_bits = arg_bits;
        h->arg_tag = arg_tag;
    }
    h->ret_tag = ret_tag;
    h->result.tag = JAV_TAG_NONE;
    h->result.bits = 0;
    jav_rt_record_alloc_obj(JAV_TAG_THREAD);

    int rc = pthread_create(&h->os_thread, NULL, jav_thread_trampoline, h);
    if (rc != 0) {
        if (has_arg) jav_rt_release_val(arg_bits, arg_tag);
        pthread_mutex_destroy(&h->lock);
        free(h);
        jav_rt_record_free_obj(JAV_TAG_THREAD);
        char msg[160];
        snprintf(msg, sizeof(msg), "Failed to create OS thread: %s", strerror(rc));
        jav_rt_panic_typed("RuntimeError", msg, filename, line);
        return NULL;
    }
    h->started = 1;
    return h;
}

JavThreadHandle *jav_rt_thread_spawn_fn(void *fn_ptr, int64_t ret_tag, const char *filename, int64_t line) {
    return spawn_impl(fn_ptr, 0, 0, JAV_TAG_NONE, ret_tag, filename, line);
}

JavThreadHandle *jav_rt_thread_spawn_fn1(void *fn_ptr, int64_t arg_bits, int64_t arg_tag, int64_t ret_tag, const char *filename, int64_t line) {
    return spawn_impl(fn_ptr, 1, arg_bits, arg_tag, ret_tag, filename, line);
}

JavThreadHandle *jav_rt_thread_retain(JavThreadHandle *h) {
    if (!h) return NULL;
    int64_t prev = jav_rc_inc(&h->refcount);
    if (prev <= 1) jav_rt_panic("Use-after-free detected on thread handle retain.", "<native>", 0);
    return h;
}

void jav_rt_thread_release(JavThreadHandle *h) {
    if (!h) return;
    int64_t rem = jav_rc_dec(&h->refcount);
    if (rem < 0) jav_rt_panic("Double-free detected on thread handle release.", "<native>", 0);
    if (rem == 0) {
        jav_rt_release_val(h->result.bits, h->result.tag);
        if (h->exc_type) jav_rt_str_release(h->exc_type);
        if (h->exc_msg) jav_rt_str_release(h->exc_msg);
        pthread_mutex_destroy(&h->lock);
        free(h);
        jav_rt_record_free_obj(JAV_TAG_THREAD);
    }
}

int64_t jav_rt_thread_join(JavThreadHandle *h, int64_t expected_tag, const char *filename, int64_t line) {
    if (!h || !h->started) {
        jav_rt_panic_typed("RuntimeError", "Cannot join an invalid thread handle.", filename, line);
        return 0;
    }
    if (h->tid == t_tid) {
        jav_rt_panic_typed("RuntimeError", "A thread cannot join itself (deadlock prevented).", filename, line);
        return 0;
    }
    pthread_mutex_lock(&h->lock);
    if (h->joined) {
        pthread_mutex_unlock(&h->lock);
        jav_rt_panic_typed("RuntimeError", "Thread handle has already been joined.", filename, line);
        return 0;
    }
    if (h->detached) {
        pthread_mutex_unlock(&h->lock);
        jav_rt_panic_typed("RuntimeError", "Cannot join a detached thread.", filename, line);
        return 0;
    }
    h->joined = 1;
    pthread_mutex_unlock(&h->lock);

    int rc = pthread_join(h->os_thread, NULL);
    if (rc != 0) {
        jav_rt_panic_typed("RuntimeError", "pthread_join failed.", filename, line);
        return 0;
    }

    pthread_mutex_lock(&h->lock);
    int failed = h->failed;
    JavStr *et = h->exc_type;
    JavStr *em = h->exc_msg;
    JavBox res = h->result;
    if (!failed) jav_rt_retain_val(res.bits, res.tag);
    pthread_mutex_unlock(&h->lock);

    if (failed) {
        jav_rt_panic_typed(
            et ? et->data : "RuntimeError",
            em ? em->data : "Worker thread failed.",
            filename,
            line);
        return 0;
    }
    if (expected_tag == JAV_TAG_F64 && res.tag == JAV_TAG_I64) {
        double d = (double)res.bits;
        int64_t bits;
        memcpy(&bits, &d, sizeof(int64_t));
        return bits;
    }
    return res.bits;
}

int64_t jav_rt_thread_detach(JavThreadHandle *h, const char *filename, int64_t line) {
    if (!h || !h->started) {
        jav_rt_panic_typed("RuntimeError", "Cannot detach an invalid thread handle.", filename, line);
        return 0;
    }
    pthread_mutex_lock(&h->lock);
    if (h->joined) {
        pthread_mutex_unlock(&h->lock);
        jav_rt_panic_typed("RuntimeError", "Cannot detach an already-joined thread.", filename, line);
        return 0;
    }
    if (h->detached) {
        pthread_mutex_unlock(&h->lock);
        jav_rt_panic_typed("RuntimeError", "Thread is already detached.", filename, line);
        return 0;
    }
    h->detached = 1;
    pthread_mutex_unlock(&h->lock);
    return pthread_detach(h->os_thread) == 0 ? 1 : 0;
}

int64_t jav_rt_thread_is_alive(JavThreadHandle *h) {
    if (!h) return 0;
    pthread_mutex_lock(&h->lock);
    int a = h->alive;
    pthread_mutex_unlock(&h->lock);
    return a ? 1 : 0;
}

void jav_rt_thread_sleep_ms(int64_t ms, const char *filename, int64_t line) {
    if (ms < 0) {
        jav_rt_panic_typed("RuntimeError", "thread.sleep milliseconds cannot be negative.", filename, line);
        return;
    }
    struct timespec req;
    req.tv_sec = ms / 1000;
    req.tv_nsec = (ms % 1000) * 1000000L;
    while (nanosleep(&req, &req) == -1 && errno == EINTR) {}
}

/* ---------- OS-Thread Mutex (`JavTMutex`) ---------- */

struct JavTMutex {
    int64_t refcount;
    pthread_mutex_t mu;
    int64_t owner_tid; /* 0 = unlocked */
};

JavTMutex *jav_rt_tmutex_new(void) {
    JavTMutex *m = (JavTMutex *)calloc(1, sizeof(JavTMutex));
    if (!m) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    m->refcount = 1;
    pthread_mutex_init(&m->mu, NULL);
    m->owner_tid = 0;
    jav_rt_record_alloc_obj(JAV_TAG_TMUTEX);
    return m;
}

JavTMutex *jav_rt_tmutex_retain(JavTMutex *m) {
    if (!m) return NULL;
    jav_rc_inc(&m->refcount);
    return m;
}

void jav_rt_tmutex_release(JavTMutex *m) {
    if (!m) return;
    int64_t rem = jav_rc_dec(&m->refcount);
    if (rem < 0) jav_rt_panic("Double-free detected on thread mutex.", "<native>", 0);
    if (rem == 0) {
        pthread_mutex_destroy(&m->mu);
        free(m);
        jav_rt_record_free_obj(JAV_TAG_TMUTEX);
    }
}

int64_t jav_rt_tmutex_acquire(JavTMutex *m, const char *filename, int64_t line) {
    if (!m) { jav_rt_panic_typed("RuntimeError", "Invalid thread mutex.", filename, line); return 0; }
    if (__atomic_load_n(&m->owner_tid, __ATOMIC_ACQUIRE) == t_tid) {
        jav_rt_panic_typed("RuntimeError", "Recursive mutex lock by same thread detected (deadlock prevented).", filename, line);
        return 0;
    }
    pthread_mutex_lock(&m->mu);
    __atomic_store_n(&m->owner_tid, t_tid, __ATOMIC_RELEASE);
    return 1;
}

int64_t jav_rt_tmutex_try_acquire(JavTMutex *m) {
    if (!m) return 0;
    if (__atomic_load_n(&m->owner_tid, __ATOMIC_ACQUIRE) == t_tid) return 0;
    if (pthread_mutex_trylock(&m->mu) == 0) {
        __atomic_store_n(&m->owner_tid, t_tid, __ATOMIC_RELEASE);
        return 1;
    }
    return 0;
}

int64_t jav_rt_tmutex_release_lock(JavTMutex *m, const char *filename, int64_t line) {
    if (!m) { jav_rt_panic_typed("RuntimeError", "Invalid thread mutex.", filename, line); return 0; }
    if (__atomic_load_n(&m->owner_tid, __ATOMIC_ACQUIRE) != t_tid) {
        jav_rt_panic_typed("RuntimeError", "Cannot unlock a thread mutex not owned by the current thread.", filename, line);
        return 0;
    }
    __atomic_store_n(&m->owner_tid, 0, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&m->mu);
    return 1;
}

/* ---------- OS-Thread Counting Semaphore (`JavTSem`) ---------- */

struct JavTSem {
    int64_t refcount;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int64_t count;
};

JavTSem *jav_rt_tsem_new(int64_t initial, const char *filename, int64_t line) {
    if (initial < 0) {
        jav_rt_panic_typed("RuntimeError", "thread.semaphore initial count cannot be negative.", filename, line);
        return NULL;
    }
    JavTSem *s = (JavTSem *)calloc(1, sizeof(JavTSem));
    if (!s) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    s->refcount = 1;
    pthread_mutex_init(&s->mu, NULL);
    pthread_cond_init(&s->cv, NULL);
    s->count = initial;
    jav_rt_record_alloc_obj(JAV_TAG_TSEM);
    return s;
}

JavTSem *jav_rt_tsem_retain(JavTSem *s) {
    if (!s) return NULL;
    jav_rc_inc(&s->refcount);
    return s;
}

void jav_rt_tsem_release(JavTSem *s) {
    if (!s) return;
    int64_t rem = jav_rc_dec(&s->refcount);
    if (rem < 0) jav_rt_panic("Double-free detected on thread semaphore.", "<native>", 0);
    if (rem == 0) {
        pthread_cond_destroy(&s->cv);
        pthread_mutex_destroy(&s->mu);
        free(s);
        jav_rt_record_free_obj(JAV_TAG_TSEM);
    }
}

int64_t jav_rt_tsem_acquire(JavTSem *s) {
    if (!s) return 0;
    pthread_mutex_lock(&s->mu);
    while (s->count <= 0) pthread_cond_wait(&s->cv, &s->mu);
    s->count--;
    pthread_mutex_unlock(&s->mu);
    return 1;
}

int64_t jav_rt_tsem_post(JavTSem *s) {
    if (!s) return 0;
    pthread_mutex_lock(&s->mu);
    s->count++;
    pthread_cond_signal(&s->cv);
    pthread_mutex_unlock(&s->mu);
    return 1;
}

int64_t jav_rt_tsem_available(JavTSem *s) {
    if (!s) return 0;
    pthread_mutex_lock(&s->mu);
    int64_t c = s->count;
    pthread_mutex_unlock(&s->mu);
    return c;
}

/* ---------- Cross-Thread FIFO Channel (`JavTChan`, Sendable-only) ---------- */

struct JavTChan {
    int64_t refcount;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    JavBox *buf;
    int64_t head;
    int64_t len;
    int64_t cap;
    int closed;
};

JavTChan *jav_rt_tchan_new(void) {
    JavTChan *ch = (JavTChan *)calloc(1, sizeof(JavTChan));
    if (!ch) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    ch->refcount = 1;
    pthread_mutex_init(&ch->mu, NULL);
    pthread_cond_init(&ch->cv, NULL);
    ch->cap = 16;
    ch->buf = (JavBox *)calloc((size_t)ch->cap, sizeof(JavBox));
    jav_rt_record_alloc_obj(JAV_TAG_TCHAN);
    return ch;
}

JavTChan *jav_rt_tchan_retain(JavTChan *ch) {
    if (!ch) return NULL;
    jav_rc_inc(&ch->refcount);
    return ch;
}

void jav_rt_tchan_release(JavTChan *ch) {
    if (!ch) return;
    int64_t rem = jav_rc_dec(&ch->refcount);
    if (rem < 0) jav_rt_panic("Double-free detected on thread channel.", "<native>", 0);
    if (rem == 0) {
        for (int64_t i = 0; i < ch->len; i++) {
            JavBox b = ch->buf[(ch->head + i) % ch->cap];
            jav_rt_release_val(b.bits, b.tag);
        }
        free(ch->buf);
        pthread_cond_destroy(&ch->cv);
        pthread_mutex_destroy(&ch->mu);
        free(ch);
        jav_rt_record_free_obj(JAV_TAG_TCHAN);
    }
}

int64_t jav_rt_tchan_send(JavTChan *ch, int64_t bits, int64_t tag, const char *filename, int64_t line) {
    if (!ch) { jav_rt_panic_typed("RuntimeError", "Invalid thread channel.", filename, line); return 0; }
    if (!jav_rt_is_sendable_tag(tag)) {
        jav_rt_panic_typed("TypeError", "Cannot send non-Sendable value over thread.channel (allowed: primitives, text, thread sync handles).", filename, line);
        return 0;
    }
    pthread_mutex_lock(&ch->mu);
    if (ch->closed) {
        pthread_mutex_unlock(&ch->mu);
        jav_rt_panic_typed("RuntimeError", "Cannot send on a closed thread channel.", filename, line);
        return 0;
    }
    if (ch->len == ch->cap) {
        int64_t new_cap = ch->cap * 2;
        JavBox *nb = (JavBox *)calloc((size_t)new_cap, sizeof(JavBox));
        for (int64_t i = 0; i < ch->len; i++) nb[i] = ch->buf[(ch->head + i) % ch->cap];
        free(ch->buf);
        ch->buf = nb;
        ch->head = 0;
        ch->cap = new_cap;
    }
    jav_rt_retain_val(bits, tag);
    int64_t idx = (ch->head + ch->len) % ch->cap;
    ch->buf[idx].bits = bits;
    ch->buf[idx].tag = tag;
    ch->len++;
    pthread_cond_signal(&ch->cv);
    pthread_mutex_unlock(&ch->mu);
    return 1;
}

int64_t jav_rt_tchan_receive(JavTChan *ch, int64_t expected_tag, const char *filename, int64_t line) {
    if (!ch) { jav_rt_panic_typed("RuntimeError", "Invalid thread channel.", filename, line); return 0; }
    pthread_mutex_lock(&ch->mu);
    while (ch->len == 0 && !ch->closed) {
        pthread_cond_wait(&ch->cv, &ch->mu);
    }
    if (ch->len == 0 && ch->closed) {
        pthread_mutex_unlock(&ch->mu);
        return 0; /* closed & empty -> nothing */
    }
    JavBox out = ch->buf[ch->head];
    ch->head = (ch->head + 1) % ch->cap;
    ch->len--;
    pthread_mutex_unlock(&ch->mu);
    if (expected_tag == JAV_TAG_F64 && out.tag == JAV_TAG_I64) {
        double d = (double)out.bits;
        int64_t bits;
        memcpy(&bits, &d, sizeof(int64_t));
        return bits;
    }
    return out.bits;
}

JavDict *jav_rt_tchan_try_receive(JavTChan *ch, const char *filename, int64_t line) {
    JavDict *d = jav_rt_dict_new(4);
    int ok = 0;
    JavBox out = {JAV_TAG_NONE, 0};
    if (ch) {
        pthread_mutex_lock(&ch->mu);
        if (ch->len > 0) {
            out = ch->buf[ch->head];
            ch->head = (ch->head + 1) % ch->cap;
            ch->len--;
            ok = 1;
        }
        pthread_mutex_unlock(&ch->mu);
    }
    JavStr *k_ok = jav_rt_str_from_cstr("ok");
    JavStr *k_val = jav_rt_str_from_cstr("value");
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_ok, JAV_TAG_STR, ok ? 1 : 0, JAV_TAG_BOOL, filename, line);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_val, JAV_TAG_STR, out.bits, out.tag, filename, line);
    jav_rt_str_release(k_ok);
    jav_rt_str_release(k_val);
    if (ok) jav_rt_release_val(out.bits, out.tag);
    return d;
}

int64_t jav_rt_tchan_close(JavTChan *ch) {
    if (!ch) return 0;
    pthread_mutex_lock(&ch->mu);
    ch->closed = 1;
    pthread_cond_broadcast(&ch->cv);
    pthread_mutex_unlock(&ch->mu);
    return 1;
}

int64_t jav_rt_tchan_is_closed(JavTChan *ch) {
    if (!ch) return 1;
    pthread_mutex_lock(&ch->mu);
    int c = ch->closed;
    pthread_mutex_unlock(&ch->mu);
    return c ? 1 : 0;
}
