#define _XOPEN_SOURCE 700
#include "jav_rt.h"

#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/*
 * Cooperative single-threaded task scheduler using POSIX poll().
 * NOTE: This provides cooperative async concurrency (interleaved nonblocking I/O
 * and timers), NOT parallel multi-core OS threading.
 */

#define GC_STATE_DYING 2

static JavTask **g_tasks = NULL;
static int64_t   g_task_len = 0;
static int64_t   g_task_cap = 0;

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
    jav_rt_task_release(t);
}

static void sched_add(JavTask *task) {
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
    jav_rt_record_alloc_obj(JAV_TAG_TASK);
    return t;
}

JavTask *jav_rt_task_retain(JavTask *task) {
    if (!task || task->gc.gc_state == GC_STATE_DYING) return task;
    if (task->gc.refcount <= 0) jav_rt_panic("Use-after-free detected on task retain.", "<native>", 0);
    task->gc.refcount++;
    return task;
}

void jav_rt_task_release(JavTask *task) {
    if (!task || task->gc.gc_state == GC_STATE_DYING) return;
    if (task->gc.refcount <= 0) jav_rt_panic("Double-free detected on task release.", "<native>", 0);
    task->gc.refcount--;
    if (task->gc.refcount == 0) {
        task->gc.gc_state = GC_STATE_DYING;
        jav_rt_gc_untrack_obj(&task->gc);
        if (task->cleanup_fn && task->user_ctx) {
            task->cleanup_fn(task->user_ctx);
            task->user_ctx = NULL;
        }
        jav_rt_release_val(task->result.bits, task->result.tag);
        if (task->exc_type) jav_rt_str_release(task->exc_type);
        if (task->exc_msg) jav_rt_str_release(task->exc_msg);
        free(task);
        jav_rt_record_free_obj(JAV_TAG_TASK);
    }
}

void jav_rt_task_complete(JavTask *task, int64_t bits, int64_t tag) {
    if (!task || task->state >= JAV_TASK_COMPLETED) return;
    jav_rt_retain_val(bits, tag);
    jav_rt_release_val(task->result.bits, task->result.tag);
    task->result.bits = bits;
    task->result.tag = tag;
    task->wait_fd = -1;
    task->wait_events = 0;
    task->wake_at_ms = 0;
    task->state = JAV_TASK_COMPLETED;
    if (task->cleanup_fn && task->user_ctx) {
        task->cleanup_fn(task->user_ctx);
        task->user_ctx = NULL;
    }
}

void jav_rt_task_fail(JavTask *task, const char *exc_type, const char *msg) {
    if (!task || task->state >= JAV_TASK_COMPLETED) return;
    if (task->exc_type) jav_rt_str_release(task->exc_type);
    if (task->exc_msg) jav_rt_str_release(task->exc_msg);
    task->exc_type = jav_rt_str_from_cstr(exc_type ? exc_type : "RuntimeError");
    task->exc_msg = jav_rt_str_from_cstr(msg ? msg : "Async task failed.");
    task->wait_fd = -1;
    task->wait_events = 0;
    task->wake_at_ms = 0;
    task->state = JAV_TASK_FAILED;
    if (task->cleanup_fn && task->user_ctx) {
        task->cleanup_fn(task->user_ctx);
        task->user_ctx = NULL;
    }
}

void jav_rt_task_cancel(JavTask *task) {
    if (!task || task->state >= JAV_TASK_COMPLETED) return;
    task->cancelled = 1;
    task->state = JAV_TASK_CANCELLED;
    task->wait_fd = -1;
    task->wait_events = 0;
    task->wake_at_ms = 0;
    if (task->cleanup_fn && task->user_ctx) {
        task->cleanup_fn(task->user_ctx);
        task->user_ctx = NULL;
    }
    /* Remove immediately from active scheduler queue so cancelled tasks free promptly */
    for (int64_t i = 0; i < g_task_len; i++) {
        if (g_tasks[i] == task) {
            sched_remove_at(i);
            break;
        }
    }
}

int64_t jav_rt_task_state(JavTask *task) {
    return task ? task->state : JAV_TASK_FAILED;
}

int64_t jav_rt_task_is_done(JavTask *task) {
    return (!task || task->state >= JAV_TASK_COMPLETED) ? 1 : 0;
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
    int64_t *pidx = (int64_t *)calloc((size_t)g_task_len, sizeof(int64_t));
    nfds_t nfds = 0;

    int any_ready = 0;
    for (int64_t i = 0; i < g_task_len; i++) {
        JavTask *t = g_tasks[i];
        if (t->state >= JAV_TASK_COMPLETED) { any_ready = 1; continue; }
        if (t->wait_fd >= 0) {
            pfds[nfds].fd = t->wait_fd;
            pfds[nfds].events = t->wait_events;
            pidx[nfds] = i;
            nfds++;
        }
        if (t->wake_at_ms > 0) {
            int64_t rem = t->wake_at_ms - now;
            if (rem <= 0) { any_ready = 1; min_wait_ms = 0; }
            else if (min_wait_ms < 0 || rem < min_wait_ms) min_wait_ms = rem;
        } else if (t->wait_fd < 0) {
            any_ready = 1;
        }
    }

    if (!any_ready && (nfds > 0 || min_wait_ms >= 0)) {
        int timeout = min_wait_ms < 0 ? 50 : (int)(min_wait_ms > 50 ? 50 : min_wait_ms);
        poll(pfds, nfds, timeout);
    }
    free(pfds);
    free(pidx);

    /* Step tasks round-robin; collect indices to remove afterwards */
    for (int64_t i = g_task_len - 1; i >= 0; i--) {
        if (i >= g_task_len) continue;
        JavTask *t = g_tasks[i];
        if (t->state >= JAV_TASK_COMPLETED) {
            sched_remove_at(i);
            continue;
        }
        t->state = JAV_TASK_RUNNING;
        int64_t done = t->step_fn ? t->step_fn(t) : 1;
        if (done || t->state >= JAV_TASK_COMPLETED) {
            sched_remove_at(i);
        }
    }
}

void jav_rt_scheduler_drain(void) {
    while (g_task_len > 0) {
        jav_rt_scheduler_step();
    }
}

int64_t jav_rt_task_await(JavTask *task, int64_t expected_tag, const char *filename, int64_t line) {
    if (!task) {
        jav_rt_panic_typed("RuntimeError", "Cannot await nothing.", filename, line);
        return 0;
    }
    if (task->state < JAV_TASK_COMPLETED) sched_add(task);
    while (task->state < JAV_TASK_COMPLETED) {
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
}
