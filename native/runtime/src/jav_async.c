#define _XOPEN_SOURCE 700
#include "jav_rt.h"

#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/*
 * Cooperative single-threaded task scheduler using POSIX poll() plus
 * cooperative Channel, Mutex, and Semaphore primitives (JAV v1.0.0, ABI v5).
 *
 * NOTE: This provides cooperative async concurrency (interleaved nonblocking I/O,
 * timers, and compiler-generated async state machines), NOT parallel multi-core
 * OS multithreading. Channels/mutexes/semaphores here are cooperative scheduler
 * primitives, NOT OS-thread synchronization primitives.
 */

#define GC_STATE_DYING 2

static _Thread_local JavTask **g_tasks = NULL;
static _Thread_local int64_t   g_task_len = 0;
static _Thread_local int64_t   g_task_cap = 0;
static _Thread_local int64_t   g_sched_cursor = 0;

static int64_t mono_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000LL + (int64_t)(ts.tv_nsec / 1000000LL);
}

static void sched_remove_at(int64_t idx) {
    if (idx < 0 || idx >= g_task_len) return;
    JavTask *t = g_tasks[idx];
    for (int64_t i = idx; i < g_task_len - 1; i++) g_tasks[i] = g_tasks[i + 1];
    g_task_len--;
    if (g_sched_cursor > idx) g_sched_cursor--;
    if (g_sched_cursor >= g_task_len) g_sched_cursor = 0;
    jav_rt_task_release(t);
}

static void sched_add(JavTask *task) {
    if (!task) return;
    for (int64_t i = 0; i < g_task_len; i++) {
        if (g_tasks[i] == task) return;
    }
    if (g_task_len >= g_task_cap) {
        g_task_cap = g_task_cap ? g_task_cap * 2 : 16;
        g_tasks = (JavTask **)realloc(g_tasks, sizeof(JavTask *) * (size_t)g_task_cap);
        if (!g_tasks) { fprintf(stderr, "Error: Out of memory in scheduler.\n"); exit(1); }
    }
    g_tasks[g_task_len++] = jav_rt_task_retain(task);
}

static void sched_unlink(JavTask *task) {
    for (int64_t i = 0; i < g_task_len; i++) {
        if (g_tasks[i] == task) {
            sched_remove_at(i);
            return;
        }
    }
}

/* ---------- Tasks ---------- */

JavTask *jav_rt_task_new(JavTaskStepFn step_fn, void *user_ctx, void (*cleanup_fn)(void *ctx)) {
    JavTask *t = (JavTask *)calloc(1, sizeof(JavTask));
    if (!t) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    jav_rt_gc_track_obj(&t->gc, JAV_TAG_TASK);
    t->state = JAV_TASK_PENDING;
    t->cancelled = 0;
    t->step_fn = step_fn;
    t->user_ctx = user_ctx;
    t->cleanup_fn = cleanup_fn;
    t->result.tag = JAV_TAG_NONE;
    t->result.bits = 0;
    t->exc_type = NULL;
    t->exc_msg = NULL;
    t->wait_fd = -1;
    t->wait_events = 0;
    t->wake_at_ms = 0;
    t->step_state = 0;
    t->frame = NULL;
    t->wait_task = NULL;
    jav_rt_record_alloc_obj(JAV_TAG_TASK);
    return t;
}

JavTask *jav_rt_task_retain(JavTask *task) {
    if (!task || task->gc.gc_state == GC_STATE_DYING) return task;
    if (jav_rc_load(&task->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on task retain.", "<native>", 0);
    jav_rc_inc(&task->gc.refcount);
    return task;
}

void jav_rt_task_release(JavTask *task) {
    if (!task || task->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&task->gc.refcount) <= 0) jav_rt_panic("Double-free detected on task release.", "<native>", 0);
    if (jav_rc_dec(&task->gc.refcount) == 0) {
        task->gc.gc_state = GC_STATE_DYING;
        jav_rt_gc_untrack_obj(&task->gc);
        if (task->cleanup_fn && task->user_ctx) {
            task->cleanup_fn(task->user_ctx);
            task->user_ctx = NULL;
        }
        if (task->wait_task) {
            JavTask *wt = task->wait_task;
            task->wait_task = NULL;
            jav_rt_task_release(wt);
        }
        if (task->frame) {
            JavClosure *fr = task->frame;
            task->frame = NULL;
            jav_rt_closure_release(fr);
        }
        jav_rt_release_val(task->result.bits, task->result.tag);
        if (task->exc_type) jav_rt_str_release(task->exc_type);
        if (task->exc_msg) jav_rt_str_release(task->exc_msg);
        free(task);
        jav_rt_record_free_obj(JAV_TAG_TASK);
    }
}

static void task_release_runtime_resources(JavTask *task) {
    task->wait_fd = -1;
    task->wait_events = 0;
    task->wake_at_ms = 0;
    if (task->cleanup_fn && task->user_ctx) {
        task->cleanup_fn(task->user_ctx);
        task->user_ctx = NULL;
    }
    if (task->frame) {
        JavClosure *fr = task->frame;
        task->frame = NULL;
        jav_rt_closure_release(fr);
    }
}

void jav_rt_task_complete(JavTask *task, int64_t bits, int64_t tag) {
    if (!task || task->state >= JAV_TASK_COMPLETED) return;
    jav_rt_retain_val(bits, tag);
    jav_rt_release_val(task->result.bits, task->result.tag);
    task->result.bits = bits;
    task->result.tag = tag;
    if (task->wait_task) {
        JavTask *wt = task->wait_task;
        task->wait_task = NULL;
        jav_rt_task_release(wt);
    }
    task->state = JAV_TASK_COMPLETED;
    task_release_runtime_resources(task);
}

void jav_rt_task_fail(JavTask *task, const char *exc_type, const char *msg) {
    if (!task || task->state >= JAV_TASK_COMPLETED) return;
    if (task->exc_type) jav_rt_str_release(task->exc_type);
    if (task->exc_msg) jav_rt_str_release(task->exc_msg);
    task->exc_type = jav_rt_str_from_cstr(exc_type ? exc_type : "RuntimeError");
    task->exc_msg = jav_rt_str_from_cstr(msg ? msg : "Async task failed.");
    if (task->wait_task) {
        JavTask *wt = task->wait_task;
        task->wait_task = NULL;
        jav_rt_task_release(wt);
    }
    task->state = JAV_TASK_FAILED;
    task_release_runtime_resources(task);
}

void jav_rt_task_fail_from_exc(JavTask *task) {
    if (!task) return;
    if (jav_rt_exc_has()) {
        JavStr *et = jav_rt_exc_type();
        JavStr *em = jav_rt_exc_message();
        jav_rt_exc_clear();
        jav_rt_task_fail(task, et ? et->data : "RuntimeError", em ? em->data : "Async task failed.");
        if (et) jav_rt_str_release(et);
        if (em) jav_rt_str_release(em);
    } else {
        jav_rt_task_fail(task, "RuntimeError", "Async task failed.");
    }
}

int64_t jav_rt_task_cancel(JavTask *task) {
    if (!task || task->state >= JAV_TASK_COMPLETED) return 0;
    task->cancelled = 1;
    task->state = JAV_TASK_CANCELLED;
    if (task->wait_task) {
        JavTask *wt = task->wait_task;
        task->wait_task = NULL;
        jav_rt_task_cancel(wt);
        jav_rt_task_release(wt);
    }
    task_release_runtime_resources(task);
    sched_unlink(task);
    return 1;
}

int64_t jav_rt_task_is_cancelled(JavTask *task) {
    return (task && task->cancelled) ? 1 : 0;
}

int64_t jav_rt_task_state(JavTask *task) {
    return task ? task->state : JAV_TASK_FAILED;
}

JavStr *jav_rt_task_state_name(JavTask *task) {
    if (!task) return jav_rt_str_from_cstr("failed");
    switch (task->state) {
        case JAV_TASK_PENDING:   return jav_rt_str_from_cstr("pending");
        case JAV_TASK_RUNNING:   return jav_rt_str_from_cstr("running");
        case JAV_TASK_COMPLETED: return jav_rt_str_from_cstr("completed");
        case JAV_TASK_FAILED:    return jav_rt_str_from_cstr("failed");
        case JAV_TASK_CANCELLED: return jav_rt_str_from_cstr("cancelled");
        default:                 return jav_rt_str_from_cstr("unknown");
    }
}

int64_t jav_rt_task_is_done(JavTask *task) {
    return (!task || task->state >= JAV_TASK_COMPLETED) ? 1 : 0;
}

/* Compiled parameterized async state-machine helpers */

JavTask *jav_rt_async_task_new(JavTaskStepFn step_fn, JavClosure *frame) {
    JavTask *t = jav_rt_task_new(step_fn, NULL, NULL);
    if (frame) t->frame = jav_rt_closure_retain(frame);
    /* Start immediately with one nonblocking step so e.g. HTTP sockets open right away! */
    sched_add(t);
    t->state = JAV_TASK_RUNNING;
    int64_t done = step_fn ? step_fn(t) : 1;
    if (done || t->state >= JAV_TASK_COMPLETED) {
        sched_unlink(t);
    }
    return t;
}

void jav_rt_task_set_step_state(JavTask *task, int64_t state) {
    if (task) task->step_state = state;
}

int64_t jav_rt_task_get_step_state(JavTask *task) {
    return task ? task->step_state : -1;
}

JavClosure *jav_rt_task_get_frame(JavTask *task) {
    return task ? task->frame : NULL;
}

void jav_rt_task_yield_on(JavTask *task, JavTask *sub_task, int64_t next_state) {
    if (!task) return;
    task->step_state = next_state;
    if (task->wait_task) {
        JavTask *old = task->wait_task;
        task->wait_task = NULL;
        jav_rt_task_release(old);
    }
    if (sub_task) {
        task->wait_task = jav_rt_task_retain(sub_task);
        if (sub_task->state < JAV_TASK_COMPLETED) {
            sched_add(sub_task);
        }
    }
}

int64_t jav_rt_task_take_wait_result(JavTask *task, int64_t expected_tag, const char *filename, int64_t line) {
    if (!task || !task->wait_task) {
        jav_rt_exc_set("RuntimeError", "Cannot await nothing.", filename, line);
        return 0;
    }
    JavTask *sub = task->wait_task;
    task->wait_task = NULL;
    if (sub->state == JAV_TASK_CANCELLED) {
        jav_rt_exc_set("CancelledError", "Task was cancelled.", filename, line);
        jav_rt_task_release(sub);
        return 0;
    }
    if (sub->state == JAV_TASK_FAILED) {
        jav_rt_exc_set(
            sub->exc_type ? sub->exc_type->data : "RuntimeError",
            sub->exc_msg ? sub->exc_msg->data : "Async task failed.",
            filename,
            line);
        jav_rt_task_release(sub);
        return 0;
    }
    int64_t bits = sub->result.bits;
    int64_t tag = sub->result.tag;
    if (expected_tag == JAV_TAG_F64 && tag == JAV_TAG_I64) {
        double d = (double)bits;
        int64_t fbits;
        memcpy(&fbits, &d, sizeof(int64_t));
        jav_rt_task_release(sub);
        return fbits;
    }
    jav_rt_retain_val(bits, tag);
    jav_rt_task_release(sub);
    return bits;
}

/* Wrapper step function running a 0-arg native JavClosure returning i64/box */
typedef struct ClosureTaskCtx {
    JavClosure *cl;
    int64_t ret_tag;
} ClosureTaskCtx;

static void closure_task_cleanup(void *p) {
    ClosureTaskCtx *ctx = (ClosureTaskCtx *)p;
    if (ctx->cl) jav_rt_closure_release(ctx->cl);
    free(ctx);
}

static int64_t closure_task_step(JavTask *task) {
    ClosureTaskCtx *ctx = (ClosureTaskCtx *)task->user_ctx;
    if (task->cancelled) return 1;
    typedef int64_t (*ClFn0)(JavClosure *);
    ClFn0 fn = (ClFn0)jav_rt_closure_fn_ptr(ctx->cl);
    jav_rt_try_push();
    int64_t res = fn ? fn(ctx->cl) : 0;
    int64_t had_exc = jav_rt_exc_has();
    if (had_exc) {
        JavStr *et = jav_rt_exc_type();
        JavStr *em = jav_rt_exc_message();
        jav_rt_exc_clear();
        jav_rt_try_pop();
        jav_rt_task_fail(task, et->data, em->data);
        jav_rt_str_release(et);
        jav_rt_str_release(em);
        return 1;
    }
    jav_rt_try_pop();
    jav_rt_task_complete(task, res, ctx->ret_tag);
    jav_rt_release_val(res, ctx->ret_tag);
    return 1;
}

JavTask *jav_rt_task_from_closure(JavClosure *cl) {
    ClosureTaskCtx *ctx = (ClosureTaskCtx *)malloc(sizeof(ClosureTaskCtx));
    ctx->cl = jav_rt_closure_retain(cl);
    ctx->ret_tag = JAV_TAG_I64;
    return jav_rt_task_new(closure_task_step, ctx, closure_task_cleanup);
}

JavTask *jav_rt_task_spawn(JavTask *task) {
    if (!task) return NULL;
    if (task->state < JAV_TASK_COMPLETED) sched_add(task);
    return jav_rt_task_retain(task);
}

/* Async timer task */
static int64_t sleep_step(JavTask *task) {
    if (task->cancelled) return 1;
    int64_t now = mono_ms();
    if (now >= task->wake_at_ms) {
        jav_rt_task_complete(task, 0, JAV_TAG_NONE);
        return 1;
    }
    return 0;
}

JavTask *jav_rt_sleep_async(double seconds) {
    JavTask *t = jav_rt_task_new(sleep_step, NULL, NULL);
    int64_t ms = seconds > 0.0 ? (int64_t)(seconds * 1000.0) : 0;
    t->wake_at_ms = mono_ms() + ms;
    sched_add(t);
    return t;
}

void jav_rt_scheduler_step(void) {
    if (g_task_len == 0) return;

    int64_t now = mono_ms();
    int64_t min_wait_ms = -1;
    struct pollfd *pfds = (struct pollfd *)calloc((size_t)g_task_len, sizeof(struct pollfd));
    nfds_t nfds = 0;

    int any_ready = 0;
    for (int64_t i = 0; i < g_task_len; i++) {
        JavTask *t = g_tasks[i];
        if (t->state >= JAV_TASK_COMPLETED) { any_ready = 1; continue; }
        if (t->wait_task != NULL) {
            if (t->wait_task->state >= JAV_TASK_COMPLETED) any_ready = 1;
            continue;
        }
        if (t->wait_fd >= 0) {
            pfds[nfds].fd = t->wait_fd;
            pfds[nfds].events = t->wait_events;
            nfds++;
        }
        if (t->wake_at_ms > 0) {
            int64_t rem = t->wake_at_ms - now;
            if (rem <= 0) { any_ready = 1; min_wait_ms = 0; }
            else if (min_wait_ms < 0 || rem < min_wait_ms) min_wait_ms = rem;
        } else if (t->wait_fd < 0 && t->step_fn != NULL) {
            any_ready = 1;
        }
    }

    if (!any_ready && (nfds > 0 || min_wait_ms >= 0)) {
        int timeout = min_wait_ms < 0 ? 50 : (int)(min_wait_ms > 50 ? 50 : min_wait_ms);
        if (nfds > 0 || timeout > 0) {
            poll(pfds, nfds, timeout);
        }
    }
    free(pfds);

    /* Snapshot current tasks in fair FIFO round-robin order so spawning/cancelling
     * inside a step never skips or starves waiting tasks. */
    int64_t snap_len = g_task_len;
    JavTask **snap = (JavTask **)malloc(sizeof(JavTask *) * (size_t)snap_len);
    if (!snap) { fprintf(stderr, "Error: Out of memory in scheduler.\n"); exit(1); }
    int64_t start = (snap_len > 0) ? (g_sched_cursor % snap_len) : 0;
    for (int64_t i = 0; i < snap_len; i++) {
        snap[i] = jav_rt_task_retain(g_tasks[(start + i) % snap_len]);
    }
    g_sched_cursor = (snap_len > 0) ? ((start + 1) % snap_len) : 0;

    for (int64_t i = 0; i < snap_len; i++) {
        JavTask *t = snap[i];
        if (t->state >= JAV_TASK_COMPLETED) {
            sched_unlink(t);
            jav_rt_task_release(t);
            continue;
        }
        /* Do not busy-spin parent async frames waiting on an unfinished child task */
        if (t->wait_task != NULL && t->wait_task->state < JAV_TASK_COMPLETED) {
            jav_rt_task_release(t);
            continue;
        }
        if (t->step_fn == NULL) {
            /* Externally completed waiter (channel/mutex/semaphore) */
            jav_rt_task_release(t);
            continue;
        }
        t->state = JAV_TASK_RUNNING;
        int64_t done = t->step_fn(t);
        if (done || t->state >= JAV_TASK_COMPLETED) {
            sched_unlink(t);
        }
        jav_rt_task_release(t);
    }
    free(snap);
}

void jav_rt_scheduler_drain(void) {
    int64_t guard = 0;
    while (g_task_len > 0) {
        int any_runnable = 0;
        for (int64_t i = 0; i < g_task_len; i++) {
            JavTask *t = g_tasks[i];
            if (t->state >= JAV_TASK_COMPLETED || t->step_fn != NULL ||
                (t->wait_task != NULL && t->wait_task->state >= JAV_TASK_COMPLETED)) {
                any_runnable = 1;
                break;
            }
        }
        if (!any_runnable) break; /* Avoid infinite spin on unresolvable external waiter */
        jav_rt_scheduler_step();
        guard++;
        if (guard > 10000000LL) break;
    }
}

int64_t jav_rt_task_await(JavTask *task, int64_t expected_tag, const char *filename, int64_t line) {
    if (!task) {
        jav_rt_panic_typed("RuntimeError", "Cannot await nothing.", filename, line);
        return 0;
    }
    if (task->state < JAV_TASK_COMPLETED && task->step_fn != NULL) sched_add(task);
    while (task->state < JAV_TASK_COMPLETED) {
        if (g_task_len == 0) {
            jav_rt_panic_typed("RuntimeError", "Deadlock detected: awaited task has no runnable producer.", filename, line);
            return 0;
        }
        int any_runnable = 0;
        for (int64_t i = 0; i < g_task_len; i++) {
            JavTask *t = g_tasks[i];
            if (t->state >= JAV_TASK_COMPLETED || t->step_fn != NULL) { any_runnable = 1; break; }
        }
        if (!any_runnable) {
            jav_rt_panic_typed("RuntimeError", "Deadlock detected: awaited task cannot make progress.", filename, line);
            return 0;
        }
        jav_rt_scheduler_step();
    }
    if (task->state == JAV_TASK_CANCELLED) {
        jav_rt_panic_typed("CancelledError", "Task was cancelled.", filename, line);
        return 0;
    }
    if (task->state == JAV_TASK_FAILED) {
        jav_rt_panic_typed(
            task->exc_type ? task->exc_type->data : "RuntimeError",
            task->exc_msg ? task->exc_msg->data : "Async task failed.",
            filename,
            line);
        return 0;
    }
    if (expected_tag == JAV_TAG_F64 && task->result.tag == JAV_TAG_I64) {
        double d = (double)task->result.bits;
        int64_t bits;
        memcpy(&bits, &d, sizeof(int64_t));
        return bits;
    }
    jav_rt_retain_val(task->result.bits, task->result.tag);
    return task->result.bits;
}

void jav_rt_scheduler_shutdown(void) {
    while (g_task_len > 0) {
        JavTask *t = g_tasks[g_task_len - 1];
        if (t->state < JAV_TASK_COMPLETED) jav_rt_task_cancel(t);
        else sched_remove_at(g_task_len - 1);
    }
    free(g_tasks);
    g_tasks = NULL;
    g_task_cap = 0;
    g_sched_cursor = 0;
}

/* ---------- Cooperative Channel (single-threaded scheduler; NOT OS thread-safe) ---------- */

static void chan_buf_push(JavChannel *ch, int64_t bits, int64_t tag) {
    if (ch->buf_len >= ch->buf_cap) {
        ch->buf_cap = ch->buf_cap ? ch->buf_cap * 2 : 8;
        ch->buf = (JavBox *)realloc(ch->buf, sizeof(JavBox) * (size_t)ch->buf_cap);
        if (!ch->buf) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    }
    jav_rt_retain_val(bits, tag);
    ch->buf[ch->buf_len].bits = bits;
    ch->buf[ch->buf_len].tag = tag;
    ch->buf_len++;
}

static JavBox chan_buf_pop(JavChannel *ch) {
    JavBox out = ch->buf[0];
    for (int64_t i = 0; i < ch->buf_len - 1; i++) ch->buf[i] = ch->buf[i + 1];
    ch->buf_len--;
    return out;
}

static void chan_push_send_waiter(JavChannel *ch, int64_t bits, int64_t tag, JavTask *t) {
    if (ch->send_len >= ch->send_cap) {
        ch->send_cap = ch->send_cap ? ch->send_cap * 2 : 8;
        ch->send_waiters = (JavSendWaiter *)realloc(ch->send_waiters, sizeof(JavSendWaiter) * (size_t)ch->send_cap);
        if (!ch->send_waiters) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    }
    jav_rt_retain_val(bits, tag);
    ch->send_waiters[ch->send_len].value.bits = bits;
    ch->send_waiters[ch->send_len].value.tag = tag;
    ch->send_waiters[ch->send_len].task = jav_rt_task_retain(t);
    ch->send_len++;
}

static void chan_push_recv_waiter(JavChannel *ch, JavTask *t) {
    if (ch->recv_len >= ch->recv_cap) {
        ch->recv_cap = ch->recv_cap ? ch->recv_cap * 2 : 8;
        ch->recv_waiters = (JavTask **)realloc(ch->recv_waiters, sizeof(JavTask *) * (size_t)ch->recv_cap);
        if (!ch->recv_waiters) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    }
    ch->recv_waiters[ch->recv_len++] = jav_rt_task_retain(t);
}

static void chan_prune_cancelled_recv(JavChannel *ch) {
    int64_t w = 0;
    for (int64_t i = 0; i < ch->recv_len; i++) {
        if (ch->recv_waiters[i]->state >= JAV_TASK_COMPLETED) {
            jav_rt_task_release(ch->recv_waiters[i]);
        } else {
            ch->recv_waiters[w++] = ch->recv_waiters[i];
        }
    }
    ch->recv_len = w;
}

static void chan_prune_cancelled_send(JavChannel *ch) {
    int64_t w = 0;
    for (int64_t i = 0; i < ch->send_len; i++) {
        if (ch->send_waiters[i].task->state >= JAV_TASK_COMPLETED) {
            jav_rt_release_val(ch->send_waiters[i].value.bits, ch->send_waiters[i].value.tag);
            jav_rt_task_release(ch->send_waiters[i].task);
        } else {
            ch->send_waiters[w++] = ch->send_waiters[i];
        }
    }
    ch->send_len = w;
}

JavChannel *jav_rt_channel_new(int64_t capacity, const char *filename, int64_t line) {
    if (capacity < 0) {
        jav_rt_panic_typed("RuntimeError", "Channel capacity cannot be negative.", filename, line);
        return NULL;
    }
    JavChannel *ch = (JavChannel *)calloc(1, sizeof(JavChannel));
    if (!ch) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    jav_rt_gc_track_obj(&ch->gc, JAV_TAG_CHANNEL);
    ch->capacity = capacity;
    ch->closed = 0;
    jav_rt_record_alloc_obj(JAV_TAG_CHANNEL);
    return ch;
}

JavChannel *jav_rt_channel_retain(JavChannel *ch) {
    if (!ch || ch->gc.gc_state == GC_STATE_DYING) return ch;
    if (jav_rc_load(&ch->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on channel retain.", "<native>", 0);
    jav_rc_inc(&ch->gc.refcount);
    return ch;
}

void jav_rt_channel_release(JavChannel *ch) {
    if (!ch || ch->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&ch->gc.refcount) <= 0) jav_rt_panic("Double-free detected on channel release.", "<native>", 0);
    if (jav_rc_dec(&ch->gc.refcount) == 0) {
        ch->gc.gc_state = GC_STATE_DYING;
        jav_rt_gc_untrack_obj(&ch->gc);
        for (int64_t i = 0; i < ch->buf_len; i++) jav_rt_release_val(ch->buf[i].bits, ch->buf[i].tag);
        for (int64_t i = 0; i < ch->send_len; i++) {
            jav_rt_release_val(ch->send_waiters[i].value.bits, ch->send_waiters[i].value.tag);
            jav_rt_task_release(ch->send_waiters[i].task);
        }
        for (int64_t i = 0; i < ch->recv_len; i++) jav_rt_task_release(ch->recv_waiters[i]);
        free(ch->buf);
        free(ch->send_waiters);
        free(ch->recv_waiters);
        free(ch);
        jav_rt_record_free_obj(JAV_TAG_CHANNEL);
    }
}

JavTask *jav_rt_channel_send(JavChannel *ch, int64_t bits, int64_t tag, const char *filename, int64_t line) {
    (void)filename; (void)line;
    JavTask *t = jav_rt_task_new(NULL, NULL, NULL);
    if (!ch || ch->closed) {
        jav_rt_task_fail(t, "RuntimeError", "Cannot send on a closed channel.");
        return t;
    }
    chan_prune_cancelled_recv(ch);
    if (ch->recv_len > 0) {
        JavTask *rt = ch->recv_waiters[0];
        for (int64_t i = 0; i < ch->recv_len - 1; i++) ch->recv_waiters[i] = ch->recv_waiters[i + 1];
        ch->recv_len--;
        jav_rt_task_complete(rt, bits, tag);
        jav_rt_task_release(rt);
        jav_rt_task_complete(t, 1, JAV_TAG_BOOL);
        return t;
    }
    if (ch->capacity == 0 || ch->buf_len < ch->capacity) {
        chan_buf_push(ch, bits, tag);
        jav_rt_task_complete(t, 1, JAV_TAG_BOOL);
        return t;
    }
    chan_push_send_waiter(ch, bits, tag, t);
    return t;
}

int64_t jav_rt_channel_try_send(JavChannel *ch, int64_t bits, int64_t tag, const char *filename, int64_t line) {
    if (!ch || ch->closed) {
        jav_rt_panic_typed("RuntimeError", "Cannot send on a closed channel.", filename, line);
        return 0;
    }
    chan_prune_cancelled_recv(ch);
    if (ch->recv_len > 0) {
        JavTask *rt = ch->recv_waiters[0];
        for (int64_t i = 0; i < ch->recv_len - 1; i++) ch->recv_waiters[i] = ch->recv_waiters[i + 1];
        ch->recv_len--;
        jav_rt_task_complete(rt, bits, tag);
        jav_rt_task_release(rt);
        return 1;
    }
    if (ch->capacity == 0 || ch->buf_len < ch->capacity) {
        chan_buf_push(ch, bits, tag);
        return 1;
    }
    return 0;
}

JavTask *jav_rt_channel_receive(JavChannel *ch, const char *filename, int64_t line) {
    (void)filename; (void)line;
    JavTask *t = jav_rt_task_new(NULL, NULL, NULL);
    if (!ch) {
        jav_rt_task_complete(t, 0, JAV_TAG_NONE);
        return t;
    }
    chan_prune_cancelled_send(ch);
    if (ch->buf_len > 0) {
        JavBox val = chan_buf_pop(ch);
        jav_rt_task_complete(t, val.bits, val.tag);
        jav_rt_release_val(val.bits, val.tag);
        if (ch->send_len > 0 && (ch->capacity == 0 || ch->buf_len < ch->capacity)) {
            JavSendWaiter sw = ch->send_waiters[0];
            for (int64_t i = 0; i < ch->send_len - 1; i++) ch->send_waiters[i] = ch->send_waiters[i + 1];
            ch->send_len--;
            chan_buf_push(ch, sw.value.bits, sw.value.tag);
            jav_rt_release_val(sw.value.bits, sw.value.tag);
            jav_rt_task_complete(sw.task, 1, JAV_TAG_BOOL);
            jav_rt_task_release(sw.task);
        }
        return t;
    }
    if (ch->send_len > 0) {
        JavSendWaiter sw = ch->send_waiters[0];
        for (int64_t i = 0; i < ch->send_len - 1; i++) ch->send_waiters[i] = ch->send_waiters[i + 1];
        ch->send_len--;
        jav_rt_task_complete(t, sw.value.bits, sw.value.tag);
        jav_rt_release_val(sw.value.bits, sw.value.tag);
        jav_rt_task_complete(sw.task, 1, JAV_TAG_BOOL);
        jav_rt_task_release(sw.task);
        return t;
    }
    if (ch->closed) {
        jav_rt_task_complete(t, 0, JAV_TAG_NONE);
        return t;
    }
    chan_push_recv_waiter(ch, t);
    return t;
}

int64_t jav_rt_channel_close(JavChannel *ch) {
    if (!ch) return 0;
    ch->closed = 1;
    for (int64_t i = 0; i < ch->recv_len; i++) {
        jav_rt_task_complete(ch->recv_waiters[i], 0, JAV_TAG_NONE);
        jav_rt_task_release(ch->recv_waiters[i]);
    }
    ch->recv_len = 0;
    for (int64_t i = 0; i < ch->send_len; i++) {
        jav_rt_release_val(ch->send_waiters[i].value.bits, ch->send_waiters[i].value.tag);
        jav_rt_task_fail(ch->send_waiters[i].task, "RuntimeError", "Channel was closed while sending.");
        jav_rt_task_release(ch->send_waiters[i].task);
    }
    ch->send_len = 0;
    return 1;
}

int64_t jav_rt_channel_is_closed(JavChannel *ch) { return ch ? ch->closed : 1; }
int64_t jav_rt_channel_len(JavChannel *ch)       { return ch ? ch->buf_len : 0; }

/* ---------- Cooperative Mutex (single-threaded scheduler; NOT OS thread-safe) ---------- */

static void task_waiter_push(JavTask ***arr, int64_t *len, int64_t *cap, JavTask *t) {
    if (*len >= *cap) {
        *cap = *cap ? *cap * 2 : 8;
        *arr = (JavTask **)realloc(*arr, sizeof(JavTask *) * (size_t)(*cap));
        if (!*arr) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    }
    (*arr)[(*len)++] = jav_rt_task_retain(t);
}

static JavTask *task_waiter_pop_live(JavTask **arr, int64_t *len) {
    while (*len > 0) {
        JavTask *t = arr[0];
        for (int64_t i = 0; i < *len - 1; i++) arr[i] = arr[i + 1];
        (*len)--;
        if (t->state < JAV_TASK_COMPLETED) return t;
        jav_rt_task_release(t);
    }
    return NULL;
}

JavMutex *jav_rt_mutex_new(void) {
    JavMutex *m = (JavMutex *)calloc(1, sizeof(JavMutex));
    if (!m) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    jav_rt_gc_track_obj(&m->gc, JAV_TAG_MUTEX);
    jav_rt_record_alloc_obj(JAV_TAG_MUTEX);
    return m;
}

JavMutex *jav_rt_mutex_retain(JavMutex *m) {
    if (!m || m->gc.gc_state == GC_STATE_DYING) return m;
    if (jav_rc_load(&m->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on mutex retain.", "<native>", 0);
    jav_rc_inc(&m->gc.refcount);
    return m;
}

void jav_rt_mutex_release(JavMutex *m) {
    if (!m || m->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&m->gc.refcount) <= 0) jav_rt_panic("Double-free detected on mutex release.", "<native>", 0);
    if (jav_rc_dec(&m->gc.refcount) == 0) {
        m->gc.gc_state = GC_STATE_DYING;
        jav_rt_gc_untrack_obj(&m->gc);
        for (int64_t i = 0; i < m->wait_len; i++) jav_rt_task_release(m->waiters[i]);
        free(m->waiters);
        free(m);
        jav_rt_record_free_obj(JAV_TAG_MUTEX);
    }
}

JavTask *jav_rt_mutex_lock(JavMutex *m) {
    JavTask *t = jav_rt_task_new(NULL, NULL, NULL);
    if (!m || !m->locked) {
        if (m) m->locked = 1;
        jav_rt_task_complete(t, 1, JAV_TAG_BOOL);
        return t;
    }
    task_waiter_push(&m->waiters, &m->wait_len, &m->wait_cap, t);
    return t;
}

int64_t jav_rt_mutex_unlock(JavMutex *m, const char *filename, int64_t line) {
    if (!m || !m->locked) {
        jav_rt_panic_typed("RuntimeError", "Cannot unlock an unlocked mutex.", filename, line);
        return 0;
    }
    JavTask *next = task_waiter_pop_live(m->waiters, &m->wait_len);
    if (next) {
        jav_rt_task_complete(next, 1, JAV_TAG_BOOL);
        jav_rt_task_release(next);
    } else {
        m->locked = 0;
    }
    return 1;
}

int64_t jav_rt_mutex_is_locked(JavMutex *m) { return m ? m->locked : 0; }

/* ---------- Cooperative Counting Semaphore (single-threaded scheduler; NOT OS thread-safe) ---------- */

JavSemaphore *jav_rt_sem_new(int64_t initial, const char *filename, int64_t line) {
    if (initial < 0) {
        jav_rt_panic_typed("RuntimeError", "Semaphore initial count cannot be negative.", filename, line);
        return NULL;
    }
    JavSemaphore *s = (JavSemaphore *)calloc(1, sizeof(JavSemaphore));
    if (!s) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    jav_rt_gc_track_obj(&s->gc, JAV_TAG_SEM);
    s->count = initial;
    jav_rt_record_alloc_obj(JAV_TAG_SEM);
    return s;
}

JavSemaphore *jav_rt_sem_retain(JavSemaphore *s) {
    if (!s || s->gc.gc_state == GC_STATE_DYING) return s;
    if (jav_rc_load(&s->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on semaphore retain.", "<native>", 0);
    jav_rc_inc(&s->gc.refcount);
    return s;
}

void jav_rt_sem_release(JavSemaphore *s) {
    if (!s || s->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&s->gc.refcount) <= 0) jav_rt_panic("Double-free detected on semaphore release.", "<native>", 0);
    if (jav_rc_dec(&s->gc.refcount) == 0) {
        s->gc.gc_state = GC_STATE_DYING;
        jav_rt_gc_untrack_obj(&s->gc);
        for (int64_t i = 0; i < s->wait_len; i++) jav_rt_task_release(s->waiters[i]);
        free(s->waiters);
        free(s);
        jav_rt_record_free_obj(JAV_TAG_SEM);
    }
}

JavTask *jav_rt_sem_acquire(JavSemaphore *s) {
    JavTask *t = jav_rt_task_new(NULL, NULL, NULL);
    if (!s || s->count > 0) {
        if (s) s->count--;
        jav_rt_task_complete(t, 1, JAV_TAG_BOOL);
        return t;
    }
    task_waiter_push(&s->waiters, &s->wait_len, &s->wait_cap, t);
    return t;
}

int64_t jav_rt_sem_release_permit(JavSemaphore *s) {
    if (!s) return 0;
    JavTask *next = task_waiter_pop_live(s->waiters, &s->wait_len);
    if (next) {
        jav_rt_task_complete(next, 1, JAV_TAG_BOOL);
        jav_rt_task_release(next);
    } else {
        s->count++;
    }
    return 1;
}

int64_t jav_rt_sem_available(JavSemaphore *s) { return s ? s->count : 0; }
