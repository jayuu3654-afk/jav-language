#define _XOPEN_SOURCE 700
#define _DEFAULT_SOURCE
#include "jav_rt.h"
#include "jav_gui.h"

#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/*
 * JAV v1.4.0 Backend-Independent Native GUI Runtime (ABI v9)
 *
 * - Loads native backend shared library dynamically (default: libjav_gui_qt6.so)
 *   so non-GUI JAV executables link zero Qt libraries.
 * - Enforces UI-thread confinement on every window/widget/layout/canvas mutation.
 * - Provides thread-safe worker-to-UI dispatch queue via `jav_rt_gui_dispatch()`.
 * - Retains JavClosure* callbacks safely, guards against destroyed handles,
 *   double-destroy, and uncontrolled recursive event dispatch.
 */

typedef struct JavGuiCbNode {
    JavClosure *closure;
    int event_kind;
    int alive;
    struct JavGuiCbNode *next;
} JavGuiCbNode;

struct JavGuiWindow {
    int64_t refcount;
    void *backend_handle;
    int destroyed;
    JavGuiCbNode *cbs;
};

struct JavGuiWidget {
    int64_t refcount;
    void *backend_handle;
    int kind;
    int destroyed;
    JavGuiCbNode *cbs;
};

struct JavGuiLayout {
    int64_t refcount;
    void *backend_handle;
    int kind;
    int destroyed;
};

struct JavGuiCanvas {
    int64_t refcount;
    void *backend_handle;
    int destroyed;
};

typedef struct JavGuiDispatchItem {
    JavClosure *closure;
    int cancelled;
} JavGuiDispatchItem;

/* Global backend state */
static pthread_mutex_t g_gui_lock = PTHREAD_MUTEX_INITIALIZER;
static void *g_gui_dl = NULL;
static const JavGuiBackend *g_be = NULL;
static int g_gui_inited = 0;
static int g_gui_shutting_down = 0;
static pthread_t g_ui_thread;
static int g_ui_thread_set = 0;
static _Thread_local int g_event_depth = 0;
static int64_t g_pending_dispatches = 0;

/* Live handle registries for safe cleanup on gui_shutdown */
static JavGuiCbNode *g_all_cbs = NULL;

static int is_ui_thread(void) {
    if (!g_ui_thread_set) return 1;
    return pthread_equal(pthread_self(), g_ui_thread) ? 1 : 0;
}

int64_t jav_rt_gui_is_ui_thread(void) {
    return is_ui_thread() ? 1 : 0;
}

static int require_ui_thread(const char *filename, int64_t line) {
    if (!is_ui_thread()) {
        jav_rt_panic_typed(
            "GUIThreadError",
            "GUI widgets and windows must only be mutated on the UI thread (use gui.dispatch from background threads).",
            filename,
            line);
        return 0;
    }
    return 1;
}

static const JavGuiBackend *load_backend(const char *filename, int64_t line) {
    pthread_mutex_lock(&g_gui_lock);
    if (g_be) {
        const JavGuiBackend *ret = g_be;
        pthread_mutex_unlock(&g_gui_lock);
        return ret;
    }
    if (g_gui_shutting_down) {
        pthread_mutex_unlock(&g_gui_lock);
        jav_rt_panic_typed("GUIError", "GUI runtime is shutting down.", filename, line);
        return NULL;
    }
    const char *env_path = getenv("JAV_GUI_BACKEND_LIB");
    const char *candidates[4];
    int nc = 0;
    if (env_path && env_path[0]) candidates[nc++] = env_path;
    candidates[nc++] = "libjav_gui_qt6.so";
    candidates[nc++] = "native/runtime/build/libjav_gui_qt6.so";
    candidates[nc++] = "./libjav_gui_qt6.so";

    void *dl = NULL;
    for (int i = 0; i < nc; i++) {
        dl = dlopen(candidates[i], RTLD_NOW | RTLD_LOCAL);
        if (dl) break;
    }
    /* Also probe relative to JAV_HOME or executable dir */
    if (!dl) {
        const char *home_dir = getenv("JAV_HOME");
        if (home_dir && home_dir[0]) {
            char buf[512];
            snprintf(buf, sizeof(buf), "%s/native/runtime/build/libjav_gui_qt6.so", home_dir);
            dl = dlopen(buf, RTLD_NOW | RTLD_LOCAL);
        }
    }
    if (!dl) {
        const char *err = dlerror();
        pthread_mutex_unlock(&g_gui_lock);
        char msg[512];
        snprintf(msg, sizeof(msg), "Native GUI backend library (libjav_gui_qt6.so) could not be loaded: %s", err ? err : "not found");
        jav_rt_panic_typed("GUIError", msg, filename, line);
        return NULL;
    }
    typedef const JavGuiBackend *(*GetTableFn)(void);
    GetTableFn fn = (GetTableFn)dlsym(dl, "jav_gui_backend_table");
    if (!fn) {
        dlclose(dl);
        pthread_mutex_unlock(&g_gui_lock);
        jav_rt_panic_typed("GUIError", "GUI backend missing jav_gui_backend_table symbol.", filename, line);
        return NULL;
    }
    const JavGuiBackend *be = fn();
    if (!be || be->abi_version != JAV_GUI_BACKEND_ABI) {
        dlclose(dl);
        pthread_mutex_unlock(&g_gui_lock);
        jav_rt_panic_typed("GUIError", "Incompatible GUI backend ABI version.", filename, line);
        return NULL;
    }
    g_gui_dl = dl;
    g_be = be;
    pthread_mutex_unlock(&g_gui_lock);
    return be;
}

static const JavGuiBackend *ensure_gui_ready(const char *filename, int64_t line) {
    const JavGuiBackend *be = load_backend(filename, line);
    if (!be) return NULL;
    if (!g_gui_inited) {
        g_ui_thread = pthread_self();
        g_ui_thread_set = 1;
        if (be->init() != 0) {
            jav_rt_panic_typed("GUIError", "Failed to initialize native GUI display/toolkit.", filename, line);
            return NULL;
        }
        g_gui_inited = 1;
    }
    return be;
}

int64_t jav_rt_gui_init(const char *filename, int64_t line) {
    return ensure_gui_ready(filename, line) ? 1 : 0;
}

static void invoke_closure_event(JavClosure *cl, int event_kind, int64_t a0, int64_t a1, const char *s0) {
    if (!cl || g_gui_shutting_down) return;
    if (g_event_depth >= 16) {
        fprintf(stderr, "Error in <gui>:\nRecursive GUI event dispatch depth limit exceeded.\n");
        return;
    }
    void *fp = jav_rt_closure_fn_ptr(cl);
    if (!fp) return;
    g_event_depth++;
    jav_rt_try_push();
    if (event_kind == JAV_GUI_EV_RESIZE || event_kind == JAV_GUI_EV_MOUSE_PRESS || event_kind == JAV_GUI_EV_MOUSE_RELEASE) {
        typedef int64_t (*Fn2)(JavClosure *, int64_t, int64_t);
        ((Fn2)fp)(cl, a0, a1);
    } else if (event_kind == JAV_GUI_EV_CHANGE && s0 != NULL) {
        JavStr *st = jav_rt_str_from_cstr(s0);
        typedef int64_t (*Fn1)(JavClosure *, int64_t);
        ((Fn1)fp)(cl, (int64_t)(uintptr_t)st);
        jav_rt_str_release(st);
    } else if (event_kind == JAV_GUI_EV_CHANGE || event_kind == JAV_GUI_EV_KEY_PRESS || event_kind == JAV_GUI_EV_KEY_RELEASE) {
        typedef int64_t (*Fn1)(JavClosure *, int64_t);
        ((Fn1)fp)(cl, a0);
    } else {
        typedef int64_t (*Fn0)(JavClosure *);
        ((Fn0)fp)(cl);
    }
    if (jav_rt_exc_has()) {
        JavStr *m = jav_rt_exc_message();
        fprintf(stderr, "Error in <gui-callback>:\n%s\n", m ? m->data : "Unhandled GUI callback error.");
        if (m) jav_rt_str_release(m);
        jav_rt_exc_clear();
    }
    jav_rt_try_pop();
    g_event_depth--;
}

static void gui_event_trampoline(void *user_ctx, int event_kind, int64_t a0, int64_t a1, const char *s0) {
    JavGuiCbNode *node = (JavGuiCbNode *)user_ctx;
    if (!node || !node->alive || !node->closure || g_gui_shutting_down) return;
    JavClosure *cl = jav_rt_closure_retain(node->closure);
    invoke_closure_event(cl, event_kind, a0, a1, s0);
    jav_rt_closure_release(cl);
}

static JavGuiCbNode *cb_node_new(JavGuiCbNode **list_head, JavClosure *cl, int event_kind) {
    JavGuiCbNode *n = (JavGuiCbNode *)calloc(1, sizeof(JavGuiCbNode));
    n->closure = cl ? jav_rt_closure_retain(cl) : NULL;
    n->event_kind = event_kind;
    n->alive = 1;
    n->next = *list_head;
    *list_head = n;
    (void)g_all_cbs;
    return n;
}

static void cb_list_free(JavGuiCbNode *head) {
    while (head) {
        JavGuiCbNode *nx = head->next;
        head->alive = 0;
        if (head->closure) {
            jav_rt_closure_release(head->closure);
            head->closure = NULL;
        }
        free(head);
        head = nx;
    }
}

static void gui_dispatch_trampoline(void *raw) {
    JavGuiDispatchItem *it = (JavGuiDispatchItem *)raw;
    __atomic_sub_fetch(&g_pending_dispatches, 1, __ATOMIC_RELAXED);
    if (!it) return;
    if (!it->cancelled && !g_gui_shutting_down && it->closure) {
        invoke_closure_event(it->closure, JAV_GUI_EV_CLICK, 0, 0, NULL);
    }
    if (it->closure) {
        jav_rt_closure_release(it->closure);
        it->closure = NULL;
    }
    free(it);
}

int64_t jav_rt_gui_pending_dispatches(void) {
    return __atomic_load_n(&g_pending_dispatches, __ATOMIC_RELAXED);
}

int64_t jav_rt_gui_dispatch(JavClosure *fn, const char *filename, int64_t line) {
    if (!fn) {
        jav_rt_panic_typed("GUIError", "gui.dispatch requires a valid callback function/closure.", filename, line);
        return 0;
    }
    const JavGuiBackend *be = ensure_gui_ready(filename, line);
    if (!be) return 0;
    JavGuiDispatchItem *it = (JavGuiDispatchItem *)calloc(1, sizeof(JavGuiDispatchItem));
    it->closure = jav_rt_closure_retain(fn);
    it->cancelled = 0;
    __atomic_add_fetch(&g_pending_dispatches, 1, __ATOMIC_RELAXED);
    if (!be->dispatch_async(gui_dispatch_trampoline, it)) {
        __atomic_sub_fetch(&g_pending_dispatches, 1, __ATOMIC_RELAXED);
        jav_rt_closure_release(it->closure);
        free(it);
        return 0;
    }
    return 1;
}

int64_t jav_rt_gui_dispatch_after(int64_t delay_ms, JavClosure *fn, const char *filename, int64_t line) {
    if (!fn || delay_ms < 0) {
        jav_rt_panic_typed("GUIError", "gui.dispatch_after requires a non-negative delay and valid callback.", filename, line);
        return 0;
    }
    const JavGuiBackend *be = ensure_gui_ready(filename, line);
    if (!be) return 0;
    JavGuiDispatchItem *it = (JavGuiDispatchItem *)calloc(1, sizeof(JavGuiDispatchItem));
    it->closure = jav_rt_closure_retain(fn);
    it->cancelled = 0;
    __atomic_add_fetch(&g_pending_dispatches, 1, __ATOMIC_RELAXED);
    if (!be->dispatch_after((int)delay_ms, gui_dispatch_trampoline, it)) {
        __atomic_sub_fetch(&g_pending_dispatches, 1, __ATOMIC_RELAXED);
        jav_rt_closure_release(it->closure);
        free(it);
        return 0;
    }
    return 1;
}

int64_t jav_rt_gui_run(const char *filename, int64_t line) {
    if (!require_ui_thread(filename, line)) return 0;
    const JavGuiBackend *be = ensure_gui_ready(filename, line);
    if (!be) return 0;
    return (int64_t)be->run();
}

int64_t jav_rt_gui_poll(int64_t max_ms, const char *filename, int64_t line) {
    if (!require_ui_thread(filename, line)) return 0;
    const JavGuiBackend *be = ensure_gui_ready(filename, line);
    if (!be) return 0;
    be->poll(max_ms >= 0 ? (int)max_ms : 10);
    return 1;
}

int64_t jav_rt_gui_quit(void) {
    if (g_be && g_gui_inited) {
        g_be->quit();
        return 1;
    }
    return 0;
}

void jav_rt_gui_shutdown(void) {
    pthread_mutex_lock(&g_gui_lock);
    if (g_gui_shutting_down) {
        pthread_mutex_unlock(&g_gui_lock);
        return;
    }
    g_gui_shutting_down = 1;
    const JavGuiBackend *be = g_be;
    int inited = g_gui_inited;
    g_gui_inited = 0;
    pthread_mutex_unlock(&g_gui_lock);
    if (be && inited && is_ui_thread()) {
        be->poll(0); /* drain pending queued callbacks safely as cancelled */
        be->shutdown();
    }
    g_ui_thread_set = 0;
    g_gui_shutting_down = 0;
}

JavStr *jav_rt_gui_backend_name(const char *filename, int64_t line) {
    const JavGuiBackend *be = load_backend(filename, line);
    return jav_rt_str_from_cstr(be && be->name ? be->name : "none");
}

JavStr *jav_rt_gui_backend_version(const char *filename, int64_t line) {
    const JavGuiBackend *be = load_backend(filename, line);
    return jav_rt_str_from_cstr(be && be->version ? be->version : "0.0.0");
}

JavStr *jav_rt_gui_platform(const char *filename, int64_t line) {
    const JavGuiBackend *be = ensure_gui_ready(filename, line);
    return jav_rt_str_from_cstr(be && be->platform_name ? be->platform_name() : "unknown");
}

int64_t jav_rt_gui_set_theme(JavStr *theme, const char *filename, int64_t line) {
    if (!require_ui_thread(filename, line)) return 0;
    const JavGuiBackend *be = ensure_gui_ready(filename, line);
    if (!be) return 0;
    const char *t = (theme && theme->length > 0) ? theme->data : "system";
    if (strcmp(t, "light") != 0 && strcmp(t, "dark") != 0 && strcmp(t, "system") != 0) {
        jav_rt_panic_typed("GUIError", "Invalid theme name (expected 'light', 'dark', or 'system').", filename, line);
        return 0;
    }
    return be->set_theme(t) ? 1 : 0;
}

/* ---------- Handle Helpers ---------- */

static int check_win(JavGuiWindow *w, const char *filename, int64_t line) {
    if (!require_ui_thread(filename, line)) return 0;
    if (!w || w->destroyed || !w->backend_handle) {
        jav_rt_panic_typed("GUIError", "Window handle is invalid or already destroyed.", filename, line);
        return 0;
    }
    return 1;
}

static int check_widget(JavGuiWidget *w, const char *filename, int64_t line) {
    if (!require_ui_thread(filename, line)) return 0;
    if (!w || w->destroyed || !w->backend_handle) {
        jav_rt_panic_typed("GUIError", "Widget handle is invalid or already destroyed.", filename, line);
        return 0;
    }
    return 1;
}

static int check_layout(JavGuiLayout *l, const char *filename, int64_t line) {
    if (!require_ui_thread(filename, line)) return 0;
    if (!l || l->destroyed || !l->backend_handle) {
        jav_rt_panic_typed("GUIError", "Layout handle is invalid or already destroyed.", filename, line);
        return 0;
    }
    return 1;
}

static int check_canvas(JavGuiCanvas *c, const char *filename, int64_t line) {
    if (!require_ui_thread(filename, line)) return 0;
    if (!c || c->destroyed || !c->backend_handle) {
        jav_rt_panic_typed("GUIError", "Canvas handle is invalid or already destroyed.", filename, line);
        return 0;
    }
    return 1;
}

static void *resolve_child_widget_ptr(int64_t bits, int64_t tag, const char *filename, int64_t line) {
    if (tag == JAV_TAG_GUI_WIDGET && bits) {
        JavGuiWidget *w = (JavGuiWidget *)(uintptr_t)bits;
        if (w->destroyed || !w->backend_handle) {
            jav_rt_panic_typed("GUIError", "Child widget is already destroyed.", filename, line);
            return NULL;
        }
        return w->backend_handle;
    }
    if (tag == JAV_TAG_GUI_LAYOUT && bits) {
        JavGuiLayout *l = (JavGuiLayout *)(uintptr_t)bits;
        if (l->destroyed || !l->backend_handle || !g_be) {
            jav_rt_panic_typed("GUIError", "Child layout is already destroyed.", filename, line);
            return NULL;
        }
        return g_be->layout_container_widget(l->backend_handle);
    }
    if (tag == JAV_TAG_GUI_CANVAS && bits) {
        JavGuiCanvas *c = (JavGuiCanvas *)(uintptr_t)bits;
        if (c->destroyed || !c->backend_handle) {
            jav_rt_panic_typed("GUIError", "Child canvas is already destroyed.", filename, line);
            return NULL;
        }
        return c->backend_handle;
    }
    jav_rt_panic_typed("TypeError", "Expected a GUI widget, layout, or canvas handle.", filename, line);
    return NULL;
}

/* ---------- Retain / Release ---------- */

JavGuiWindow *jav_rt_gui_window_retain(JavGuiWindow *w) {
    if (!w) return NULL;
    jav_rc_inc(&w->refcount);
    return w;
}

void jav_rt_gui_window_release(JavGuiWindow *w) {
    if (!w) return;
    if (jav_rc_dec(&w->refcount) == 0) {
        cb_list_free(w->cbs);
        w->cbs = NULL;
        if (!w->destroyed && w->backend_handle && g_be && g_gui_inited) {
            g_be->window_destroy(w->backend_handle);
        }
        w->backend_handle = NULL;
        w->destroyed = 1;
        free(w);
        jav_rt_record_free_obj(JAV_TAG_GUI_WINDOW);
    }
}

JavGuiWidget *jav_rt_gui_widget_retain(JavGuiWidget *w) {
    if (!w) return NULL;
    jav_rc_inc(&w->refcount);
    return w;
}

void jav_rt_gui_widget_release(JavGuiWidget *w) {
    if (!w) return;
    if (jav_rc_dec(&w->refcount) == 0) {
        cb_list_free(w->cbs);
        w->cbs = NULL;
        if (!w->destroyed && w->backend_handle && g_be && g_gui_inited) {
            g_be->widget_destroy(w->backend_handle);
        }
        w->backend_handle = NULL;
        w->destroyed = 1;
        free(w);
        jav_rt_record_free_obj(JAV_TAG_GUI_WIDGET);
    }
}

JavGuiLayout *jav_rt_gui_layout_retain(JavGuiLayout *l) {
    if (!l) return NULL;
    jav_rc_inc(&l->refcount);
    return l;
}

void jav_rt_gui_layout_release(JavGuiLayout *l) {
    if (!l) return;
    if (jav_rc_dec(&l->refcount) == 0) {
        if (!l->destroyed && l->backend_handle && g_be && g_gui_inited) {
            g_be->layout_destroy(l->backend_handle);
        }
        l->backend_handle = NULL;
        l->destroyed = 1;
        free(l);
        jav_rt_record_free_obj(JAV_TAG_GUI_LAYOUT);
    }
}

JavGuiCanvas *jav_rt_gui_canvas_retain(JavGuiCanvas *c) {
    if (!c) return NULL;
    jav_rc_inc(&c->refcount);
    return c;
}

void jav_rt_gui_canvas_release(JavGuiCanvas *c) {
    if (!c) return;
    if (jav_rc_dec(&c->refcount) == 0) {
        if (!c->destroyed && c->backend_handle && g_be && g_gui_inited) {
            g_be->widget_destroy(c->backend_handle);
        }
        c->backend_handle = NULL;
        c->destroyed = 1;
        free(c);
        jav_rt_record_free_obj(JAV_TAG_GUI_CANVAS);
    }
}

/* ---------- Windows ---------- */

JavGuiWindow *jav_rt_gui_create_window(JavStr *title, int64_t width, int64_t height, int64_t resizable, const char *filename, int64_t line) {
    if (!require_ui_thread(filename, line)) return NULL;
    if (width <= 0 || height <= 0 || width > 16384 || height > 16384) {
        jav_rt_panic_typed("GUIError", "Window dimensions must be between 1 and 16384.", filename, line);
        return NULL;
    }
    const JavGuiBackend *be = ensure_gui_ready(filename, line);
    if (!be) return NULL;
    void *h = be->window_create(title ? title->data : "JAV Application", (int)width, (int)height, resizable ? 1 : 0);
    if (!h) { jav_rt_panic_typed("GUIError", "Failed to create native window.", filename, line); return NULL; }
    JavGuiWindow *w = (JavGuiWindow *)calloc(1, sizeof(JavGuiWindow));
    w->refcount = 1;
    w->backend_handle = h;
    jav_rt_record_alloc_obj(JAV_TAG_GUI_WINDOW);
    return w;
}

int64_t jav_rt_gui_win_show(JavGuiWindow *w, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_show(w->backend_handle); return 1; }
int64_t jav_rt_gui_win_hide(JavGuiWindow *w, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_hide(w->backend_handle); return 1; }
int64_t jav_rt_gui_win_close(JavGuiWindow *w, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_close(w->backend_handle); return 1; }

int64_t jav_rt_gui_win_destroy(JavGuiWindow *w, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return 0;
    if (!w || w->destroyed) return 0;
    cb_list_free(w->cbs);
    w->cbs = NULL;
    w->destroyed = 1;
    if (w->backend_handle && g_be && g_gui_inited) { g_be->window_destroy(w->backend_handle); w->backend_handle = NULL; }
    return 1;
}

int64_t jav_rt_gui_win_set_title(JavGuiWindow *w, JavStr *title, const char *f, int64_t l) {
    if (!check_win(w, f, l)) return 0;
    g_be->window_set_title(w->backend_handle, title ? title->data : "");
    return 1;
}

JavStr *jav_rt_gui_win_get_title(JavGuiWindow *w, const char *f, int64_t l) {
    if (!check_win(w, f, l)) return jav_rt_str_from_cstr("");
    const char *t = g_be->window_get_title(w->backend_handle);
    return jav_rt_str_from_cstr(t ? t : "");
}

int64_t jav_rt_gui_win_resize(JavGuiWindow *w, int64_t width, int64_t height, const char *f, int64_t l) {
    if (!check_win(w, f, l)) return 0;
    if (width <= 0 || height <= 0) { jav_rt_panic_typed("GUIError", "Window size must be positive.", f, l); return 0; }
    g_be->window_resize(w->backend_handle, (int)width, (int)height);
    return 1;
}

JavDict *jav_rt_gui_win_size(JavGuiWindow *w, const char *f, int64_t l) {
    JavDict *d = jav_rt_dict_new(4);
    if (!check_win(w, f, l)) return d;
    int ww = 0, hh = 0;
    g_be->window_get_size(w->backend_handle, &ww, &hh);
    JavStr *kw = jav_rt_str_from_cstr("width"), *kh = jav_rt_str_from_cstr("height");
    jav_rt_dict_set(d, (int64_t)(uintptr_t)kw, JAV_TAG_STR, ww, JAV_TAG_I64, f, l);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)kh, JAV_TAG_STR, hh, JAV_TAG_I64, f, l);
    jav_rt_str_release(kw); jav_rt_str_release(kh);
    return d;
}

int64_t jav_rt_gui_win_set_min_size(JavGuiWindow *w, int64_t mw, int64_t mh, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_set_min_size(w->backend_handle, (int)mw, (int)mh); return 1; }
int64_t jav_rt_gui_win_set_max_size(JavGuiWindow *w, int64_t mw, int64_t mh, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_set_max_size(w->backend_handle, (int)mw, (int)mh); return 1; }
int64_t jav_rt_gui_win_minimize(JavGuiWindow *w, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_minimize(w->backend_handle); return 1; }
int64_t jav_rt_gui_win_maximize(JavGuiWindow *w, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_maximize(w->backend_handle); return 1; }
int64_t jav_rt_gui_win_restore(JavGuiWindow *w, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_restore(w->backend_handle); return 1; }
int64_t jav_rt_gui_win_fullscreen(JavGuiWindow *w, int64_t en, const char *f, int64_t l) { if (!check_win(w, f, l)) return 0; g_be->window_set_fullscreen(w->backend_handle, en ? 1 : 0); return 1; }
int64_t jav_rt_gui_win_is_visible(JavGuiWindow *w) { return (w && !w->destroyed && w->backend_handle && g_be) ? g_be->window_is_visible(w->backend_handle) : 0; }
double jav_rt_gui_win_dpi_scale(JavGuiWindow *w, const char *f, int64_t l) { if (!check_win(w, f, l)) return 1.0; return g_be->dpi_scale(w->backend_handle); }
int64_t jav_rt_gui_win_set_icon(JavGuiWindow *w, JavStr *path, const char *f, int64_t l) { if (!check_win(w, f, l) || !path) return 0; return g_be->window_set_icon(w->backend_handle, path->data) ? 1 : 0; }

int64_t jav_rt_gui_win_set_content(JavGuiWindow *w, int64_t child_bits, int64_t child_tag, const char *f, int64_t l) {
    if (!check_win(w, f, l)) return 0;
    if (child_tag == JAV_TAG_GUI_LAYOUT && child_bits) {
        JavGuiLayout *ly = (JavGuiLayout *)(uintptr_t)child_bits;
        if (ly->destroyed) { jav_rt_panic_typed("GUIError", "Layout is already destroyed.", f, l); return 0; }
        g_be->window_set_content_layout(w->backend_handle, ly->backend_handle);
        return 1;
    }
    void *ptr = resolve_child_widget_ptr(child_bits, child_tag, f, l);
    if (!ptr) return 0;
    g_be->window_set_content_widget(w->backend_handle, ptr);
    return 1;
}

int64_t jav_rt_gui_win_on_close(JavGuiWindow *w, JavClosure *cb, const char *f, int64_t l) {
    if (!check_win(w, f, l) || !cb) return 0;
    JavGuiCbNode *n = cb_node_new(&w->cbs, cb, JAV_GUI_EV_CLOSE);
    g_be->window_set_event_cb(w->backend_handle, JAV_GUI_EV_CLOSE, gui_event_trampoline, n);
    return 1;
}

int64_t jav_rt_gui_win_on_resize(JavGuiWindow *w, JavClosure *cb, const char *f, int64_t l) {
    if (!check_win(w, f, l) || !cb) return 0;
    JavGuiCbNode *n = cb_node_new(&w->cbs, cb, JAV_GUI_EV_RESIZE);
    g_be->window_set_event_cb(w->backend_handle, JAV_GUI_EV_RESIZE, gui_event_trampoline, n);
    return 1;
}

int64_t jav_rt_gui_win_shortcut(JavGuiWindow *w, JavStr *key_seq, JavClosure *cb, const char *f, int64_t l) {
    if (!check_win(w, f, l) || !key_seq || !cb) return 0;
    JavGuiCbNode *n = cb_node_new(&w->cbs, cb, JAV_GUI_EV_SHORTCUT);
    g_be->window_add_shortcut(w->backend_handle, key_seq->data, gui_event_trampoline, n);
    return 1;
}

int64_t jav_rt_gui_win_add_menu(JavGuiWindow *w, JavGuiWidget *menu, const char *f, int64_t l) {
    if (!check_win(w, f, l) || !check_widget(menu, f, l)) return 0;
    g_be->window_add_menu(w->backend_handle, menu->backend_handle);
    return 1;
}

int64_t jav_rt_gui_win_add_toolbar(JavGuiWindow *w, JavGuiWidget *tb, const char *f, int64_t l) {
    if (!check_win(w, f, l) || !check_widget(tb, f, l)) return 0;
    g_be->window_add_toolbar(w->backend_handle, tb->backend_handle);
    return 1;
}

/* ---------- Widgets ---------- */

static JavGuiWidget *make_widget(int kind, const char *txt, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return NULL;
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return NULL;
    void *h = be->widget_create(kind, txt ? txt : "");
    if (!h) { jav_rt_panic_typed("GUIError", "Failed to create native widget.", f, l); return NULL; }
    JavGuiWidget *w = (JavGuiWidget *)calloc(1, sizeof(JavGuiWidget));
    w->refcount = 1;
    w->backend_handle = h;
    w->kind = kind;
    jav_rt_record_alloc_obj(JAV_TAG_GUI_WIDGET);
    return w;
}

JavGuiWidget *jav_rt_gui_label(JavStr *t, const char *f, int64_t l)     { return make_widget(JAV_GUI_W_LABEL, t ? t->data : "", f, l); }
JavGuiWidget *jav_rt_gui_button(JavStr *t, const char *f, int64_t l)    { return make_widget(JAV_GUI_W_BUTTON, t ? t->data : "Button", f, l); }
JavGuiWidget *jav_rt_gui_input(JavStr *p, const char *f, int64_t l)     { return make_widget(JAV_GUI_W_INPUT, p ? p->data : "", f, l); }
JavGuiWidget *jav_rt_gui_textarea(JavStr *t, const char *f, int64_t l)  { return make_widget(JAV_GUI_W_TEXTAREA, t ? t->data : "", f, l); }
JavGuiWidget *jav_rt_gui_checkbox(JavStr *t, const char *f, int64_t l)  { return make_widget(JAV_GUI_W_CHECKBOX, t ? t->data : "", f, l); }
JavGuiWidget *jav_rt_gui_radio(JavStr *t, const char *f, int64_t l)     { return make_widget(JAV_GUI_W_RADIO, t ? t->data : "", f, l); }
JavGuiWidget *jav_rt_gui_dropdown(const char *f, int64_t l)             { return make_widget(JAV_GUI_W_DROPDOWN, "", f, l); }
JavGuiWidget *jav_rt_gui_image(JavStr *p, const char *f, int64_t l)     { return make_widget(JAV_GUI_W_IMAGE, p ? p->data : "", f, l); }
JavGuiWidget *jav_rt_gui_scroll(const char *f, int64_t l)               { return make_widget(JAV_GUI_W_SCROLL, "", f, l); }
JavGuiWidget *jav_rt_gui_list(const char *f, int64_t l)                 { return make_widget(JAV_GUI_W_LIST, "", f, l); }
JavGuiWidget *jav_rt_gui_separator(JavStr *o, const char *f, int64_t l) { return make_widget(JAV_GUI_W_SEPARATOR, o ? o->data : "horizontal", f, l); }
JavGuiWidget *jav_rt_gui_tabs(const char *f, int64_t l)                 { return make_widget(JAV_GUI_W_TABS, "", f, l); }
JavGuiWidget *jav_rt_gui_menu(JavStr *t, const char *f, int64_t l)      { return make_widget(JAV_GUI_W_MENU, t ? t->data : "Menu", f, l); }
JavGuiWidget *jav_rt_gui_toolbar(JavStr *t, const char *f, int64_t l)   { return make_widget(JAV_GUI_W_TOOLBAR, t ? t->data : "Tools", f, l); }

JavGuiWidget *jav_rt_gui_slider(int64_t min_v, int64_t max_v, const char *f, int64_t l) {
    JavGuiWidget *w = make_widget(JAV_GUI_W_SLIDER, "", f, l);
    if (w) g_be->widget_set_range(w->backend_handle, (int)min_v, (int)max_v);
    return w;
}

JavGuiWidget *jav_rt_gui_progress(int64_t min_v, int64_t max_v, const char *f, int64_t l) {
    JavGuiWidget *w = make_widget(JAV_GUI_W_PROGRESS, "", f, l);
    if (w) g_be->widget_set_range(w->backend_handle, (int)min_v, (int)max_v);
    return w;
}

JavGuiWidget *jav_rt_gui_table(int64_t rows, int64_t cols, const char *f, int64_t l) {
    if (rows < 0 || cols < 0 || rows > 100000 || cols > 1000) {
        jav_rt_panic_typed("GUIError", "Invalid table dimensions.", f, l);
        return NULL;
    }
    JavGuiWidget *w = make_widget(JAV_GUI_W_TABLE, "", f, l);
    if (w) g_be->table_set_size(w->backend_handle, (int)rows, (int)cols);
    return w;
}

int64_t jav_rt_gui_w_destroy(JavGuiWidget *w, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return 0;
    if (!w || w->destroyed) return 0;
    cb_list_free(w->cbs);
    w->cbs = NULL;
    w->destroyed = 1;
    if (w->backend_handle && g_be && g_gui_inited) { g_be->widget_destroy(w->backend_handle); w->backend_handle = NULL; }
    return 1;
}

int64_t jav_rt_gui_w_set_text(JavGuiWidget *w, JavStr *t, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_text(w->backend_handle, t ? t->data : ""); return 1; }
JavStr *jav_rt_gui_w_get_text(JavGuiWidget *w, const char *f, int64_t l) {
    if (!check_widget(w, f, l)) return jav_rt_str_from_cstr("");
    char *s = g_be->widget_get_text(w->backend_handle);
    JavStr *r = jav_rt_str_from_cstr(s ? s : "");
    if (s) g_be->free_str(s);
    return r;
}
int64_t jav_rt_gui_w_set_enabled(JavGuiWidget *w, int64_t en, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_enabled(w->backend_handle, en ? 1 : 0); return 1; }
int64_t jav_rt_gui_w_is_enabled(JavGuiWidget *w, const char *f, int64_t l) { return check_widget(w, f, l) ? g_be->widget_is_enabled(w->backend_handle) : 0; }
int64_t jav_rt_gui_w_set_visible(JavGuiWidget *w, int64_t vis, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_visible(w->backend_handle, vis ? 1 : 0); return 1; }
int64_t jav_rt_gui_w_set_checked(JavGuiWidget *w, int64_t chk, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_checked(w->backend_handle, chk ? 1 : 0); return 1; }
int64_t jav_rt_gui_w_is_checked(JavGuiWidget *w, const char *f, int64_t l) { return check_widget(w, f, l) ? g_be->widget_is_checked(w->backend_handle) : 0; }
int64_t jav_rt_gui_w_set_value(JavGuiWidget *w, int64_t val, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_value(w->backend_handle, (int)val); return 1; }
int64_t jav_rt_gui_w_get_value(JavGuiWidget *w, const char *f, int64_t l) { return check_widget(w, f, l) ? g_be->widget_get_value(w->backend_handle) : 0; }
int64_t jav_rt_gui_w_set_range(JavGuiWidget *w, int64_t a, int64_t b, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_range(w->backend_handle, (int)a, (int)b); return 1; }
int64_t jav_rt_gui_w_set_min_size(JavGuiWidget *w, int64_t a, int64_t b, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_min_size(w->backend_handle, (int)a, (int)b); return 1; }
int64_t jav_rt_gui_w_set_max_size(JavGuiWidget *w, int64_t a, int64_t b, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_max_size(w->backend_handle, (int)a, (int)b); return 1; }
int64_t jav_rt_gui_w_set_tooltip(JavGuiWidget *w, JavStr *t, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_tooltip(w->backend_handle, t ? t->data : ""); return 1; }
int64_t jav_rt_gui_w_focus(JavGuiWidget *w, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_focus(w->backend_handle); return 1; }
int64_t jav_rt_gui_w_set_style(JavGuiWidget *w, JavStr *css, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_style(w->backend_handle, css ? css->data : ""); return 1; }
int64_t jav_rt_gui_w_set_accessible(JavGuiWidget *w, JavStr *name, JavStr *desc, JavStr *role, const char *f, int64_t l) {
    if (!check_widget(w, f, l)) return 0;
    g_be->widget_set_accessible(w->backend_handle, name ? name->data : "", desc ? desc->data : "", role ? role->data : "");
    return 1;
}

static int64_t attach_w_cb(JavGuiWidget *w, int ev, JavClosure *cb, const char *f, int64_t l) {
    if (!check_widget(w, f, l) || !cb) return 0;
    JavGuiCbNode *n = cb_node_new(&w->cbs, cb, ev);
    g_be->widget_set_event_cb(w->backend_handle, ev, gui_event_trampoline, n);
    return 1;
}

int64_t jav_rt_gui_w_on_click(JavGuiWidget *w, JavClosure *cb, const char *f, int64_t l)         { return attach_w_cb(w, JAV_GUI_EV_CLICK, cb, f, l); }
int64_t jav_rt_gui_w_on_change(JavGuiWidget *w, JavClosure *cb, const char *f, int64_t l)        { return attach_w_cb(w, JAV_GUI_EV_CHANGE, cb, f, l); }
int64_t jav_rt_gui_w_on_key_press(JavGuiWidget *w, JavClosure *cb, const char *f, int64_t l)     { return attach_w_cb(w, JAV_GUI_EV_KEY_PRESS, cb, f, l); }
int64_t jav_rt_gui_w_on_key_release(JavGuiWidget *w, JavClosure *cb, const char *f, int64_t l)   { return attach_w_cb(w, JAV_GUI_EV_KEY_RELEASE, cb, f, l); }
int64_t jav_rt_gui_w_on_mouse_press(JavGuiWidget *w, JavClosure *cb, const char *f, int64_t l)   { return attach_w_cb(w, JAV_GUI_EV_MOUSE_PRESS, cb, f, l); }
int64_t jav_rt_gui_w_on_mouse_release(JavGuiWidget *w, JavClosure *cb, const char *f, int64_t l) { return attach_w_cb(w, JAV_GUI_EV_MOUSE_RELEASE, cb, f, l); }
int64_t jav_rt_gui_w_on_focus(JavGuiWidget *w, JavClosure *cb, const char *f, int64_t l)         { return attach_w_cb(w, JAV_GUI_EV_FOCUS, cb, f, l); }
int64_t jav_rt_gui_w_on_blur(JavGuiWidget *w, JavClosure *cb, const char *f, int64_t l)          { return attach_w_cb(w, JAV_GUI_EV_BLUR, cb, f, l); }
int64_t jav_rt_gui_w_emit_click(JavGuiWidget *w, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_trigger_click(w->backend_handle); return 1; }

int64_t jav_rt_gui_w_add_item(JavGuiWidget *w, JavStr *item, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_add_item(w->backend_handle, item ? item->data : ""); return 1; }
int64_t jav_rt_gui_w_clear_items(JavGuiWidget *w, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_clear_items(w->backend_handle); return 1; }
int64_t jav_rt_gui_w_item_count(JavGuiWidget *w, const char *f, int64_t l) { return check_widget(w, f, l) ? g_be->widget_item_count(w->backend_handle) : 0; }
int64_t jav_rt_gui_w_set_selected(JavGuiWidget *w, int64_t idx, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->widget_set_selected_index(w->backend_handle, (int)idx); return 1; }
int64_t jav_rt_gui_w_get_selected(JavGuiWidget *w, const char *f, int64_t l) { return check_widget(w, f, l) ? g_be->widget_get_selected_index(w->backend_handle) : -1; }

int64_t jav_rt_gui_table_set_header(JavGuiWidget *w, int64_t col, JavStr *text, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->table_set_header(w->backend_handle, (int)col, text ? text->data : ""); return 1; }
int64_t jav_rt_gui_table_set_cell(JavGuiWidget *w, int64_t row, int64_t col, JavStr *text, const char *f, int64_t l) { if (!check_widget(w, f, l)) return 0; g_be->table_set_cell(w->backend_handle, (int)row, (int)col, text ? text->data : ""); return 1; }
JavStr *jav_rt_gui_table_get_cell(JavGuiWidget *w, int64_t row, int64_t col, const char *f, int64_t l) {
    if (!check_widget(w, f, l)) return jav_rt_str_from_cstr("");
    char *s = g_be->table_get_cell(w->backend_handle, (int)row, (int)col);
    JavStr *r = jav_rt_str_from_cstr(s ? s : "");
    if (s) g_be->free_str(s);
    return r;
}

int64_t jav_rt_gui_scroll_set_child(JavGuiWidget *sw, int64_t child_bits, int64_t child_tag, const char *f, int64_t l) {
    if (!check_widget(sw, f, l)) return 0;
    void *ptr = resolve_child_widget_ptr(child_bits, child_tag, f, l);
    if (!ptr) return 0;
    g_be->scroll_set_child(sw->backend_handle, ptr);
    return 1;
}

int64_t jav_rt_gui_tabs_add_tab(JavGuiWidget *tw, JavStr *title, int64_t child_bits, int64_t child_tag, const char *f, int64_t l) {
    if (!check_widget(tw, f, l)) return 0;
    void *ptr = resolve_child_widget_ptr(child_bits, child_tag, f, l);
    if (!ptr) return 0;
    g_be->tabs_add_tab(tw->backend_handle, title ? title->data : "Tab", ptr);
    return 1;
}

int64_t jav_rt_gui_menu_add_action(JavGuiWidget *mw, JavStr *title, JavStr *shortcut, JavClosure *cb, const char *f, int64_t l) {
    if (!check_widget(mw, f, l)) return 0;
    JavGuiCbNode *n = cb ? cb_node_new(&mw->cbs, cb, JAV_GUI_EV_CLICK) : NULL;
    g_be->menu_add_action(mw->backend_handle, title ? title->data : "", shortcut ? shortcut->data : "", gui_event_trampoline, n);
    return 1;
}

int64_t jav_rt_gui_toolbar_add_action(JavGuiWidget *tb, JavStr *title, JavClosure *cb, const char *f, int64_t l) {
    if (!check_widget(tb, f, l)) return 0;
    JavGuiCbNode *n = cb ? cb_node_new(&tb->cbs, cb, JAV_GUI_EV_CLICK) : NULL;
    g_be->toolbar_add_action(tb->backend_handle, title ? title->data : "", gui_event_trampoline, n);
    return 1;
}

int64_t jav_rt_gui_set_tab_order(JavGuiWidget *a, JavGuiWidget *b, const char *f, int64_t l) {
    if (!check_widget(a, f, l) || !check_widget(b, f, l)) return 0;
    g_be->set_tab_order(a->backend_handle, b->backend_handle);
    return 1;
}

/* ---------- Layouts ---------- */

static JavGuiLayout *make_layout(int kind, int64_t spacing, int64_t padding, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return NULL;
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return NULL;
    void *h = be->layout_create(kind, (int)(spacing >= 0 ? spacing : 8), (int)(padding >= 0 ? padding : 8));
    if (!h) { jav_rt_panic_typed("GUIError", "Failed to create layout.", f, l); return NULL; }
    JavGuiLayout *ly = (JavGuiLayout *)calloc(1, sizeof(JavGuiLayout));
    ly->refcount = 1;
    ly->backend_handle = h;
    ly->kind = kind;
    jav_rt_record_alloc_obj(JAV_TAG_GUI_LAYOUT);
    return ly;
}

JavGuiLayout *jav_rt_gui_vertical(int64_t s, int64_t p, const char *f, int64_t l)   { return make_layout(JAV_GUI_L_VERTICAL, s, p, f, l); }
JavGuiLayout *jav_rt_gui_horizontal(int64_t s, int64_t p, const char *f, int64_t l) { return make_layout(JAV_GUI_L_HORIZONTAL, s, p, f, l); }
JavGuiLayout *jav_rt_gui_grid(int64_t s, int64_t p, const char *f, int64_t l)       { return make_layout(JAV_GUI_L_GRID, s, p, f, l); }
JavGuiLayout *jav_rt_gui_fixed(const char *f, int64_t l)                            { return make_layout(JAV_GUI_L_FIXED, 0, 0, f, l); }

int64_t jav_rt_gui_layout_add(JavGuiLayout *ly, int64_t child_bits, int64_t child_tag, int64_t stretch, const char *f, int64_t l) {
    if (!check_layout(ly, f, l)) return 0;
    if (child_tag == JAV_TAG_GUI_LAYOUT && child_bits) {
        JavGuiLayout *cl = (JavGuiLayout *)(uintptr_t)child_bits;
        if (cl->destroyed) { jav_rt_panic_typed("GUIError", "Child layout destroyed.", f, l); return 0; }
        g_be->layout_add_layout(ly->backend_handle, cl->backend_handle, (int)stretch);
        return 1;
    }
    void *ptr = resolve_child_widget_ptr(child_bits, child_tag, f, l);
    if (!ptr) return 0;
    g_be->layout_add_widget(ly->backend_handle, ptr, (int)stretch, 0);
    return 1;
}

int64_t jav_rt_gui_layout_add_grid(JavGuiLayout *ly, int64_t child_bits, int64_t child_tag, int64_t row, int64_t col, const char *f, int64_t l) {
    if (!check_layout(ly, f, l)) return 0;
    void *ptr = resolve_child_widget_ptr(child_bits, child_tag, f, l);
    if (!ptr) return 0;
    g_be->layout_add_grid(ly->backend_handle, ptr, (int)row, (int)col, 1, 1);
    return 1;
}

int64_t jav_rt_gui_layout_place(JavGuiLayout *ly, JavGuiWidget *w, int64_t x, int64_t y, int64_t bw, int64_t bh, const char *f, int64_t l) {
    if (!check_layout(ly, f, l) || !check_widget(w, f, l)) return 0;
    g_be->layout_place_fixed(ly->backend_handle, w->backend_handle, (int)x, (int)y, (int)bw, (int)bh);
    return 1;
}

int64_t jav_rt_gui_layout_set_margins(JavGuiLayout *ly, int64_t lf, int64_t tp, int64_t rt, int64_t bt, const char *f, int64_t l) {
    if (!check_layout(ly, f, l)) return 0;
    g_be->layout_set_margins(ly->backend_handle, (int)lf, (int)tp, (int)rt, (int)bt);
    return 1;
}

int64_t jav_rt_gui_layout_set_spacing(JavGuiLayout *ly, int64_t sp, const char *f, int64_t l) {
    if (!check_layout(ly, f, l)) return 0;
    g_be->layout_set_spacing(ly->backend_handle, (int)sp);
    return 1;
}

/* ---------- Drawing Canvas ---------- */

JavGuiCanvas *jav_rt_gui_canvas(int64_t width, int64_t height, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return NULL;
    if (width <= 0 || height <= 0 || width > 8192 || height > 8192) {
        jav_rt_panic_typed("GUIError", "Canvas dimensions must be between 1 and 8192.", f, l);
        return NULL;
    }
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return NULL;
    void *h = be->canvas_create((int)width, (int)height);
    JavGuiCanvas *c = (JavGuiCanvas *)calloc(1, sizeof(JavGuiCanvas));
    c->refcount = 1;
    c->backend_handle = h;
    jav_rt_record_alloc_obj(JAV_TAG_GUI_CANVAS);
    return c;
}

int64_t jav_rt_gui_canvas_clear(JavGuiCanvas *c, JavStr *col, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_clear(c->backend_handle, col ? col->data : "#ffffff"); return 1; }
int64_t jav_rt_gui_canvas_line(JavGuiCanvas *c, double x1, double y1, double x2, double y2, JavStr *col, double w, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_draw_line(c->backend_handle, x1, y1, x2, y2, col ? col->data : "#000000", w > 0 ? w : 1.0); return 1; }
int64_t jav_rt_gui_canvas_rect(JavGuiCanvas *c, double x, double y, double bw, double bh, JavStr *col, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_draw_rect(c->backend_handle, x, y, bw, bh, col ? col->data : "#3366ff", "", 0.0); return 1; }
int64_t jav_rt_gui_canvas_rounded_rect(JavGuiCanvas *c, double x, double y, double bw, double bh, double r, JavStr *col, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_draw_rounded_rect(c->backend_handle, x, y, bw, bh, r, r, col ? col->data : "#3366ff", "", 0.0); return 1; }
int64_t jav_rt_gui_canvas_circle(JavGuiCanvas *c, double cx, double cy, double r, JavStr *col, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_draw_circle(c->backend_handle, cx, cy, r, col ? col->data : "#ffcc00", "", 0.0); return 1; }
int64_t jav_rt_gui_canvas_text(JavGuiCanvas *c, JavStr *t, double x, double y, JavStr *col, double sz, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_draw_text(c->backend_handle, t ? t->data : "", x, y, col ? col->data : "#111111", sz > 0 ? sz : 14.0); return 1; }
int64_t jav_rt_gui_canvas_image(JavGuiCanvas *c, JavStr *p, double x, double y, double bw, double bh, const char *f, int64_t l) { if (!check_canvas(c, f, l) || !p) return 0; return g_be->canvas_draw_image(c->backend_handle, p->data, x, y, bw, bh) ? 1 : 0; }
int64_t jav_rt_gui_canvas_save(JavGuiCanvas *c, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_save(c->backend_handle); return 1; }
int64_t jav_rt_gui_canvas_restore(JavGuiCanvas *c, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_restore(c->backend_handle); return 1; }
int64_t jav_rt_gui_canvas_translate(JavGuiCanvas *c, double dx, double dy, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_translate(c->backend_handle, dx, dy); return 1; }
int64_t jav_rt_gui_canvas_rotate(JavGuiCanvas *c, double deg, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_rotate(c->backend_handle, deg); return 1; }
int64_t jav_rt_gui_canvas_scale(JavGuiCanvas *c, double sx, double sy, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_scale(c->backend_handle, sx, sy); return 1; }
int64_t jav_rt_gui_canvas_clip(JavGuiCanvas *c, double x, double y, double bw, double bh, const char *f, int64_t l) { if (!check_canvas(c, f, l)) return 0; g_be->canvas_clip_rect(c->backend_handle, x, y, bw, bh); return 1; }
int64_t jav_rt_gui_canvas_render_png(JavGuiCanvas *c, JavStr *path, const char *f, int64_t l) { if (!check_canvas(c, f, l) || !path) return 0; return g_be->canvas_render_png(c->backend_handle, path->data) ? 1 : 0; }

/* ---------- Dialogs, Clipboard & Notifications ---------- */

JavStr *jav_rt_gui_open_file(JavGuiWindow *p, JavStr *title, JavStr *filter, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return jav_rt_str_from_cstr("");
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return jav_rt_str_from_cstr("");
    char *s = be->dialog_open_file((p && !p->destroyed) ? p->backend_handle : NULL, title ? title->data : "Open File", filter ? filter->data : "");
    JavStr *r = jav_rt_str_from_cstr(s ? s : "");
    if (s) be->free_str(s);
    return r;
}

JavStr *jav_rt_gui_save_file(JavGuiWindow *p, JavStr *title, JavStr *filter, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return jav_rt_str_from_cstr("");
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return jav_rt_str_from_cstr("");
    char *s = be->dialog_save_file((p && !p->destroyed) ? p->backend_handle : NULL, title ? title->data : "Save File", filter ? filter->data : "");
    JavStr *r = jav_rt_str_from_cstr(s ? s : "");
    if (s) be->free_str(s);
    return r;
}

JavStr *jav_rt_gui_pick_dir(JavGuiWindow *p, JavStr *title, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return jav_rt_str_from_cstr("");
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return jav_rt_str_from_cstr("");
    char *s = be->dialog_pick_dir((p && !p->destroyed) ? p->backend_handle : NULL, title ? title->data : "Select Directory");
    JavStr *r = jav_rt_str_from_cstr(s ? s : "");
    if (s) be->free_str(s);
    return r;
}

int64_t jav_rt_gui_message(JavGuiWindow *p, JavStr *title, JavStr *text, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return 0;
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return 0;
    be->dialog_message((p && !p->destroyed) ? p->backend_handle : NULL, title ? title->data : "Message", text ? text->data : "");
    return 1;
}

int64_t jav_rt_gui_confirm(JavGuiWindow *p, JavStr *title, JavStr *text, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return 0;
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return 0;
    return be->dialog_confirm((p && !p->destroyed) ? p->backend_handle : NULL, title ? title->data : "Confirm", text ? text->data : "") ? 1 : 0;
}

int64_t jav_rt_gui_clipboard_set(JavStr *text, const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return 0;
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return 0;
    be->clipboard_set(text ? text->data : "");
    return 1;
}

JavStr *jav_rt_gui_clipboard_get(const char *f, int64_t l) {
    if (!require_ui_thread(f, l)) return jav_rt_str_from_cstr("");
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return jav_rt_str_from_cstr("");
    char *s = be->clipboard_get();
    JavStr *r = jav_rt_str_from_cstr(s ? s : "");
    if (s) be->free_str(s);
    return r;
}

int64_t jav_rt_gui_notify(JavStr *title, JavStr *body, const char *f, int64_t l) {
    const JavGuiBackend *be = ensure_gui_ready(f, l);
    if (!be) return 0;
    return be->notify(title ? title->data : "JAV", body ? body->data : "") ? 1 : 0;
}
