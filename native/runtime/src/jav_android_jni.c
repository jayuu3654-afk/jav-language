#define _POSIX_C_SOURCE 200809L
#include "jav_android.h"
#include "jav_android_hw.h"
#include "jav_rt.h"

#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/*
 * JAV v1.7.0 Android Lifecycle, Generation-Tagged Widget Registry,
 * Closure Callback Bridge, UI-Thread Dispatch Queue & JNI RegisterNatives.
 *
 * - Compiles on Linux x86-64 (for host ASan/LSan/TSan unit testing without NDK).
 * - Under `__ANDROID__`, exports JNI_OnLoad with RegisterNatives onto
 *   `JavBootstrapActivity`, caches jmethodIDs once, invokes compiled ARM64
 *   `jav_fn___jav_main()` + lifecycle closures + button click closures on the
 *   Android UI thread, and creates real native Android Views (zero WebView).
 *
 * Lock discipline: NEVER hold `g_and_lock` while invoking arbitrary JAV closures
 * or calling back into Java/JNI (prevents deadlocks!).
 */

typedef struct JavAndCbSlot {
    JavAndroidLifecycleCb cb;
    void *ctx;
} JavAndCbSlot;

typedef struct JavAndWidgetSlot {
    uint32_t generation;
    int kind;
    int alive;
    void *cb_ptr;
    void (*cb_release)(void *);
} JavAndWidgetSlot;

typedef struct JavAndDispatchNode {
    void *cb_ptr;
    void (*cb_release)(void *);
    struct JavAndDispatchNode *next;
} JavAndDispatchNode;

static pthread_mutex_t g_and_lock = PTHREAD_MUTEX_INITIALIZER;
static int g_and_inited = 0;
static int g_and_state = JAV_AND_STATE_NONE;
static JavAndCbSlot g_and_cbs[8];
static JavClosure *g_and_jav_lc_cbs[8];

static JavAndWidgetSlot *g_and_widgets = NULL;
static uint32_t g_and_wcap = 0;

static JavAndDispatchNode *g_disp_head = NULL;
static JavAndDispatchNode *g_disp_tail = NULL;
static int g_disp_count = 0;

static pthread_t g_and_ui_thread;
static int g_and_ui_thread_set = 0;

/* Generation-tagged handle encoding: upper 32 bits = gen (>=1), lower 32 bits = slot+1 */
static int64_t encode_handle(uint32_t idx, uint32_t gen) {
    return (int64_t)(((uint64_t)gen << 32) | (uint64_t)(idx + 1U));
}

static int decode_handle_locked(int64_t handle_id, uint32_t *out_idx) {
    if (handle_id <= 0 || !g_and_widgets) return 0;
    uint32_t gen = (uint32_t)((uint64_t)handle_id >> 32);
    uint32_t slot1 = (uint32_t)((uint64_t)handle_id & 0xFFFFFFFFULL);
    if (gen == 0 || slot1 == 0) return 0;
    uint32_t idx = slot1 - 1U;
    if (idx >= g_and_wcap) return 0;
    if (!g_and_widgets[idx].alive || g_and_widgets[idx].generation != gen) return 0;
    if (out_idx) *out_idx = idx;
    return 1;
}

static void release_closure_void(void *p) {
    if (p) jav_rt_closure_release((JavClosure *)p);
}

static void invoke_jav_closure0(void *p) {
    if (!p) return;
    JavClosure *cl = (JavClosure *)p;
    void *fp = jav_rt_closure_fn_ptr(cl);
    if (!fp) return;
    jav_rt_try_push();
    typedef int64_t (*Fn0)(JavClosure *);
    ((Fn0)fp)(cl);
    if (jav_rt_exc_has()) {
        JavStr *msg = jav_rt_exc_message();
#ifdef __ANDROID__
        extern void jav_android_log_error(const char *s);
        jav_android_log_error(msg ? msg->data : "Unhandled JAV callback error.");
#else
        fprintf(stderr, "Error in <android-callback>:\n%s\n", msg ? msg->data : "Unhandled JAV callback error.");
#endif
        if (msg) jav_rt_str_release(msg);
        jav_rt_exc_clear();
    }
    jav_rt_try_pop();
}

static int is_and_ui_thread(void) {
    if (!g_and_ui_thread_set) return 1;
    return pthread_equal(pthread_self(), g_and_ui_thread) ? 1 : 0;
}

int64_t jav_rt_and_is_ui_thread(void) {
    return is_and_ui_thread() ? 1 : 0;
}

static int require_and_ui_thread(const char *filename, int64_t line) {
    if (!is_and_ui_thread()) {
        jav_rt_panic_typed(
            "AndroidUIThreadError",
            "Android UI views can only be created or mutated on the Android UI thread (use android_ui.dispatch).",
            filename,
            line);
        return 0;
    }
    return 1;
}

int jav_android_abi_version(void) {
    return JAV_ANDROID_ABI_VERSION;
}

int jav_android_init(void) {
    pthread_mutex_lock(&g_and_lock);
    if (g_and_inited) {
        pthread_mutex_unlock(&g_and_lock);
        return 0;
    }
    g_and_inited = 1;
    g_and_state = JAV_AND_STATE_NONE;
    memset(g_and_cbs, 0, sizeof(g_and_cbs));
    memset(g_and_jav_lc_cbs, 0, sizeof(g_and_jav_lc_cbs));
    g_and_widgets = NULL;
    g_and_wcap = 0;
    g_disp_head = g_disp_tail = NULL;
    g_disp_count = 0;
    g_and_ui_thread = pthread_self();
    g_and_ui_thread_set = 1;
    pthread_mutex_unlock(&g_and_lock);
    return 1;
}

int jav_android_is_initialized(void) {
    pthread_mutex_lock(&g_and_lock);
    int r = g_and_inited;
    pthread_mutex_unlock(&g_and_lock);
    return r;
}

int jav_android_lifecycle_state(void) {
    pthread_mutex_lock(&g_and_lock);
    int s = g_and_state;
    pthread_mutex_unlock(&g_and_lock);
    return s;
}

int64_t jav_rt_and_lifecycle_state(void) {
    return (int64_t)jav_android_lifecycle_state();
}

int jav_android_set_lifecycle_cb(int event_kind, JavAndroidLifecycleCb cb, void *user_ctx) {
    if (event_kind < JAV_AND_EV_CREATE || event_kind > JAV_AND_EV_DESTROY) return 0;
    pthread_mutex_lock(&g_and_lock);
    g_and_cbs[event_kind].cb = cb;
    g_and_cbs[event_kind].ctx = user_ctx;
    pthread_mutex_unlock(&g_and_lock);
    return 1;
}

int jav_android_dispatch_lifecycle(int event_kind) {
    if (event_kind < JAV_AND_EV_CREATE || event_kind > JAV_AND_EV_DESTROY) return 0;
    pthread_mutex_lock(&g_and_lock);
    if (!g_and_inited) {
        pthread_mutex_unlock(&g_and_lock);
        return 0;
    }
    switch (event_kind) {
        case JAV_AND_EV_CREATE:  g_and_state = JAV_AND_STATE_CREATED;   break;
        case JAV_AND_EV_START:   g_and_state = JAV_AND_STATE_STARTED;   break;
        case JAV_AND_EV_RESUME:  g_and_state = JAV_AND_STATE_RESUMED;   break;
        case JAV_AND_EV_PAUSE:   g_and_state = JAV_AND_STATE_PAUSED;    break;
        case JAV_AND_EV_STOP:    g_and_state = JAV_AND_STATE_STOPPED;   break;
        case JAV_AND_EV_RESTART: g_and_state = JAV_AND_STATE_STARTED;   break;
        case JAV_AND_EV_DESTROY: g_and_state = JAV_AND_STATE_DESTROYED; break;
        default: break;
    }
    JavAndroidLifecycleCb cb = g_and_cbs[event_kind].cb;
    void *ctx = g_and_cbs[event_kind].ctx;
    JavClosure *jcl = g_and_jav_lc_cbs[event_kind];
    if (jcl) jav_rt_closure_retain(jcl);
    pthread_mutex_unlock(&g_and_lock);

    if (cb) cb(event_kind, ctx);
    if (jcl) {
        invoke_jav_closure0(jcl);
        jav_rt_closure_release(jcl);
    }
    if (event_kind == JAV_AND_EV_PAUSE)   jav_android_hw_on_pause();
    if (event_kind == JAV_AND_EV_STOP)    jav_android_hw_on_stop();
    if (event_kind == JAV_AND_EV_RESUME)  jav_android_hw_on_resume();
    if (event_kind == JAV_AND_EV_DESTROY) jav_android_hw_shutdown();
    return 1;
}

int64_t jav_android_widget_alloc(int kind) {
    if (kind < JAV_AND_W_TEXT || kind > JAV_AND_W_PANEL) return 0;
    pthread_mutex_lock(&g_and_lock);
    if (!g_and_inited) {
        pthread_mutex_unlock(&g_and_lock);
        return 0;
    }
    uint32_t chosen = UINT32_MAX;
    for (uint32_t i = 0; i < g_and_wcap; i++) {
        if (!g_and_widgets[i].alive) { chosen = i; break; }
    }
    if (chosen == UINT32_MAX) {
        uint32_t ncap = g_and_wcap ? g_and_wcap * 2U : 16U;
        JavAndWidgetSlot *nw = (JavAndWidgetSlot *)realloc(g_and_widgets, sizeof(JavAndWidgetSlot) * (size_t)ncap);
        if (!nw) {
            pthread_mutex_unlock(&g_and_lock);
            return 0;
        }
        memset(nw + g_and_wcap, 0, sizeof(JavAndWidgetSlot) * (size_t)(ncap - g_and_wcap));
        g_and_widgets = nw;
        chosen = g_and_wcap;
        g_and_wcap = ncap;
    }
    uint32_t gen = g_and_widgets[chosen].generation + 1U;
    if (gen == 0) gen = 1U;
    g_and_widgets[chosen].generation = gen;
    g_and_widgets[chosen].kind = kind;
    g_and_widgets[chosen].alive = 1;
    g_and_widgets[chosen].cb_ptr = NULL;
    g_and_widgets[chosen].cb_release = NULL;
    int64_t handle = encode_handle(chosen, gen);
    pthread_mutex_unlock(&g_and_lock);
    return handle;
}

int jav_android_widget_is_alive(int64_t handle_id) {
    pthread_mutex_lock(&g_and_lock);
    int ok = decode_handle_locked(handle_id, NULL);
    pthread_mutex_unlock(&g_and_lock);
    return ok;
}

int jav_android_widget_kind(int64_t handle_id) {
    pthread_mutex_lock(&g_and_lock);
    uint32_t idx = 0;
    int k = decode_handle_locked(handle_id, &idx) ? g_and_widgets[idx].kind : 0;
    pthread_mutex_unlock(&g_and_lock);
    return k;
}

int jav_android_widget_destroy(int64_t handle_id) {
    void *old_cb = NULL;
    void (*old_rel)(void *) = NULL;
    pthread_mutex_lock(&g_and_lock);
    uint32_t idx = 0;
    if (!decode_handle_locked(handle_id, &idx)) {
        pthread_mutex_unlock(&g_and_lock);
        return 0;
    }
    g_and_widgets[idx].alive = 0;
    g_and_widgets[idx].generation++;
    if (g_and_widgets[idx].generation == 0) g_and_widgets[idx].generation = 1U;
    old_cb = g_and_widgets[idx].cb_ptr;
    old_rel = g_and_widgets[idx].cb_release;
    g_and_widgets[idx].cb_ptr = NULL;
    g_and_widgets[idx].cb_release = NULL;
    pthread_mutex_unlock(&g_and_lock);
    if (old_cb && old_rel) old_rel(old_cb);
    return 1;
}

int jav_android_live_widget_count(void) {
    pthread_mutex_lock(&g_and_lock);
    int count = 0;
    for (uint32_t i = 0; i < g_and_wcap; i++) {
        if (g_and_widgets[i].alive) count++;
    }
    pthread_mutex_unlock(&g_and_lock);
    return count;
}

int jav_android_set_widget_cb(int64_t handle_id, void *cb_ptr, void (*release_fn)(void *)) {
    void *old_cb = NULL;
    void (*old_rel)(void *) = NULL;
    pthread_mutex_lock(&g_and_lock);
    uint32_t idx = 0;
    if (!decode_handle_locked(handle_id, &idx)) {
        pthread_mutex_unlock(&g_and_lock);
        return 0;
    }
    old_cb = g_and_widgets[idx].cb_ptr;
    old_rel = g_and_widgets[idx].cb_release;
    g_and_widgets[idx].cb_ptr = cb_ptr;
    g_and_widgets[idx].cb_release = release_fn;
    pthread_mutex_unlock(&g_and_lock);
    if (old_cb && old_rel) old_rel(old_cb);
    return 1;
}

void *jav_android_get_widget_cb(int64_t handle_id) {
    pthread_mutex_lock(&g_and_lock);
    uint32_t idx = 0;
    void *p = decode_handle_locked(handle_id, &idx) ? g_and_widgets[idx].cb_ptr : NULL;
    pthread_mutex_unlock(&g_and_lock);
    return p;
}

int jav_android_clear_widget_cb(int64_t handle_id) {
    return jav_android_set_widget_cb(handle_id, NULL, NULL);
}

int jav_android_trigger_widget_cb(int64_t handle_id, void (*invoke_fn)(void *)) {
    if (!invoke_fn) return 0;
    pthread_mutex_lock(&g_and_lock);
    uint32_t idx = 0;
    if (!decode_handle_locked(handle_id, &idx) || !g_and_widgets[idx].cb_ptr) {
        pthread_mutex_unlock(&g_and_lock);
        return 0;
    }
    void *cb = g_and_widgets[idx].cb_ptr;
    int is_jav = (g_and_widgets[idx].cb_release == release_closure_void);
    if (is_jav) jav_rt_closure_retain((JavClosure *)cb);
    pthread_mutex_unlock(&g_and_lock);

    invoke_fn(cb);
    if (is_jav) jav_rt_closure_release((JavClosure *)cb);
    return 1;
}

int64_t jav_android_enqueue_dispatch(void *cb_ptr, void (*release_fn)(void *)) {
    if (!cb_ptr) return 0;
    JavAndDispatchNode *node = (JavAndDispatchNode *)calloc(1, sizeof(JavAndDispatchNode));
    if (!node) return 0;
    node->cb_ptr = cb_ptr;
    node->cb_release = release_fn;
    node->next = NULL;
    pthread_mutex_lock(&g_and_lock);
    if (!g_and_inited) {
        pthread_mutex_unlock(&g_and_lock);
        if (release_fn) release_fn(cb_ptr);
        free(node);
        return 0;
    }
    if (g_disp_tail) g_disp_tail->next = node;
    else g_disp_head = node;
    g_disp_tail = node;
    g_disp_count++;
    pthread_mutex_unlock(&g_and_lock);
    return 1;
}

int jav_android_run_next_dispatch(void (*invoke_fn)(void *)) {
    pthread_mutex_lock(&g_and_lock);
    JavAndDispatchNode *n = g_disp_head;
    if (!n) {
        pthread_mutex_unlock(&g_and_lock);
        return 0;
    }
    g_disp_head = n->next;
    if (!g_disp_head) g_disp_tail = NULL;
    g_disp_count--;
    pthread_mutex_unlock(&g_and_lock);

    if (invoke_fn && n->cb_ptr) invoke_fn(n->cb_ptr);
    if (n->cb_ptr && n->cb_release) n->cb_release(n->cb_ptr);
    free(n);
    return 1;
}

int jav_android_pending_dispatch_count(void) {
    pthread_mutex_lock(&g_and_lock);
    int c = g_disp_count;
    pthread_mutex_unlock(&g_and_lock);
    return c;
}

void jav_android_shutdown(void) {
    pthread_mutex_lock(&g_and_lock);
    JavAndWidgetSlot *ws = g_and_widgets;
    uint32_t wcap = g_and_wcap;
    g_and_widgets = NULL;
    g_and_wcap = 0;

    JavAndDispatchNode *dh = g_disp_head;
    g_disp_head = g_disp_tail = NULL;
    g_disp_count = 0;

    JavClosure *lcs[8];
    for (int i = 0; i < 8; i++) {
        lcs[i] = g_and_jav_lc_cbs[i];
        g_and_jav_lc_cbs[i] = NULL;
    }
    memset(g_and_cbs, 0, sizeof(g_and_cbs));
    g_and_inited = 0;
    g_and_state = JAV_AND_STATE_NONE;
    g_and_ui_thread_set = 0;
    pthread_mutex_unlock(&g_and_lock);

    /* Release closures & queued items strictly OUTSIDE the lock */
    while (dh) {
        JavAndDispatchNode *nx = dh->next;
        if (dh->cb_ptr && dh->cb_release) dh->cb_release(dh->cb_ptr);
        free(dh);
        dh = nx;
    }
    for (int i = 0; i < 8; i++) {
        if (lcs[i]) jav_rt_closure_release(lcs[i]);
    }
    if (ws) {
        for (uint32_t i = 0; i < wcap; i++) {
            if (ws[i].cb_ptr && ws[i].cb_release) ws[i].cb_release(ws[i].cb_ptr);
        }
        free(ws);
    }
}

/* ---------- Platform JNI Hook Declarations ---------- */

#ifdef __ANDROID__
#include <android/log.h>
#include <jni.h>

#ifndef JAV_ANDROID_ACTIVITY_CLASS
#define JAV_ANDROID_ACTIVITY_CLASS "com/example/javapp/JavBootstrapActivity"
#endif

extern int64_t jav_fn___jav_main(void) __attribute__((weak));

static JavaVM *g_jvm = NULL;
static jobject g_activity_global = NULL;
static jclass  g_activity_cls_global = NULL;
static jmethodID g_mid_create_view = NULL;
static jmethodID g_mid_add_view = NULL;
static jmethodID g_mid_remove_view = NULL;
static jmethodID g_mid_set_content = NULL;
static jmethodID g_mid_set_text = NULL;
static jmethodID g_mid_get_text = NULL;
static jmethodID g_mid_set_visible = NULL;
static jmethodID g_mid_set_enabled = NULL;
static jmethodID g_mid_set_padding = NULL;
static jmethodID g_mid_set_size = NULL;
static jmethodID g_mid_set_style = NULL;
static jmethodID g_mid_destroy_view = NULL;
static jmethodID g_mid_post_dispatch = NULL;

static pthread_mutex_t g_out_lock = PTHREAD_MUTEX_INITIALIZER;
static char g_out_buf[16384];
static int64_t g_out_len = 0;
static int64_t g_click_count = 0;
static int g_main_executed = 0;

void jav_android_log_error(const char *s) {
    __android_log_print(ANDROID_LOG_ERROR, "JAV", "%s", s ? s : "error");
}

void jav_android_append_output(const char *data, int64_t len) {
    if (!data || len <= 0) return;
    pthread_mutex_lock(&g_out_lock);
    int64_t space = (int64_t)sizeof(g_out_buf) - 1 - g_out_len;
    if (space > 0) {
        int64_t n = len < space ? len : space;
        memcpy(g_out_buf + g_out_len, data, (size_t)n);
        g_out_len += n;
        g_out_buf[g_out_len] = '\0';
    }
    pthread_mutex_unlock(&g_out_lock);
}

static JNIEnv *attach_jni_env(int *did_attach) {
    *did_attach = 0;
    if (!g_jvm) return NULL;
    JNIEnv *env = NULL;
    jint rc = (*g_jvm)->GetEnv(g_jvm, (void **)&env, JNI_VERSION_1_6);
    if (rc == JNI_OK && env) return env;
    if (rc == JNI_EDETACHED) {
        if ((*g_jvm)->AttachCurrentThread(g_jvm, &env, NULL) == JNI_OK && env) {
            *did_attach = 1;
            return env;
        }
    }
    return NULL;
}

static void detach_jni_if_needed(int did_attach) {
    if (did_attach && g_jvm) (*g_jvm)->DetachCurrentThread(g_jvm);
}

static void check_jni_exc(JNIEnv *env, const char *op) {
    if ((*env)->ExceptionCheck(env)) {
        __android_log_print(ANDROID_LOG_ERROR, "JAV", "JNI exception during %s", op);
        (*env)->ExceptionDescribe(env);
        (*env)->ExceptionClear(env);
    }
}

static void jni_create_view(int64_t id, int kind, const char *text) {
    if (!g_activity_global || !g_mid_create_view) return;
    int da = 0;
    JNIEnv *env = attach_jni_env(&da);
    if (!env) return;
    jstring jt = (*env)->NewStringUTF(env, text ? text : "");
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_create_view, (jlong)id, (jint)kind, jt);
    (*env)->DeleteLocalRef(env, jt);
    check_jni_exc(env, "createView");
    detach_jni_if_needed(da);
}

static void jni_add_view(int64_t parent_id, int64_t child_id) {
    if (!g_activity_global || !g_mid_add_view) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_add_view, (jlong)parent_id, (jlong)child_id);
    check_jni_exc(env, "addViewToParent"); detach_jni_if_needed(da);
}

static void jni_remove_view(int64_t parent_id, int64_t child_id) {
    if (!g_activity_global || !g_mid_remove_view) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_remove_view, (jlong)parent_id, (jlong)child_id);
    check_jni_exc(env, "removeViewFromParent"); detach_jni_if_needed(da);
}

static void jni_set_content(int64_t root_id) {
    if (!g_activity_global || !g_mid_set_content) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_set_content, (jlong)root_id);
    check_jni_exc(env, "setRootView"); detach_jni_if_needed(da);
}

static void jni_set_text(int64_t id, const char *text) {
    if (!g_activity_global || !g_mid_set_text) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    jstring jt = (*env)->NewStringUTF(env, text ? text : "");
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_set_text, (jlong)id, jt);
    (*env)->DeleteLocalRef(env, jt);
    check_jni_exc(env, "setViewText"); detach_jni_if_needed(da);
}

static JavStr *jni_get_text(int64_t id) {
    if (!g_activity_global || !g_mid_get_text) return jav_rt_str_from_cstr("");
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return jav_rt_str_from_cstr("");
    jstring js = (jstring)(*env)->CallObjectMethod(env, g_activity_global, g_mid_get_text, (jlong)id);
    check_jni_exc(env, "getViewText");
    JavStr *res = NULL;
    if (js) {
        const char *utf = (*env)->GetStringUTFChars(env, js, NULL);
        res = jav_rt_str_from_cstr(utf ? utf : "");
        if (utf) (*env)->ReleaseStringUTFChars(env, js, utf);
        (*env)->DeleteLocalRef(env, js);
    } else {
        res = jav_rt_str_from_cstr("");
    }
    detach_jni_if_needed(da);
    return res;
}

static void jni_set_visible(int64_t id, int vis) {
    if (!g_activity_global || !g_mid_set_visible) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_set_visible, (jlong)id, (jboolean)(vis ? JNI_TRUE : JNI_FALSE));
    check_jni_exc(env, "setViewVisible"); detach_jni_if_needed(da);
}

static void jni_set_enabled(int64_t id, int en) {
    if (!g_activity_global || !g_mid_set_enabled) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_set_enabled, (jlong)id, (jboolean)(en ? JNI_TRUE : JNI_FALSE));
    check_jni_exc(env, "setViewEnabled"); detach_jni_if_needed(da);
}

static void jni_set_padding(int64_t id, int pad) {
    if (!g_activity_global || !g_mid_set_padding) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_set_padding, (jlong)id, (jint)pad);
    check_jni_exc(env, "setViewPadding"); detach_jni_if_needed(da);
}

static void jni_set_size(int64_t id, int w, int h) {
    if (!g_activity_global || !g_mid_set_size) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_set_size, (jlong)id, (jint)w, (jint)h);
    check_jni_exc(env, "setViewSize"); detach_jni_if_needed(da);
}

static void jni_set_style(int64_t id, const char *bg, const char *fg, int sp) {
    if (!g_activity_global || !g_mid_set_style) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    jstring jbg = (*env)->NewStringUTF(env, bg ? bg : "");
    jstring jfg = (*env)->NewStringUTF(env, fg ? fg : "");
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_set_style, (jlong)id, jbg, jfg, (jint)sp);
    (*env)->DeleteLocalRef(env, jbg);
    (*env)->DeleteLocalRef(env, jfg);
    check_jni_exc(env, "setViewStyle"); detach_jni_if_needed(da);
}

static void jni_destroy_view(int64_t id) {
    if (!g_activity_global || !g_mid_destroy_view) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_destroy_view, (jlong)id);
    check_jni_exc(env, "destroyView"); detach_jni_if_needed(da);
}

static void jni_post_dispatch(void) {
    if (!g_activity_global || !g_mid_post_dispatch) return;
    int da = 0; JNIEnv *env = attach_jni_env(&da); if (!env) return;
    (*env)->CallVoidMethod(env, g_activity_global, g_mid_post_dispatch);
    check_jni_exc(env, "postUiDispatch"); detach_jni_if_needed(da);
}

/* Native methods registered onto JavBootstrapActivity via RegisterNatives */
static void jni_on_create(JNIEnv *env, jclass cls, jobject activity) {
    (void)cls;
    if (g_activity_global) {
        (*env)->DeleteGlobalRef(env, g_activity_global);
        g_activity_global = NULL;
    }
    if (activity) g_activity_global = (*env)->NewGlobalRef(env, activity);
    jav_android_init();
    jav_rt_init();
    pthread_mutex_lock(&g_out_lock);
    g_out_len = 0;
    g_out_buf[0] = '\0';
    g_click_count = 0;
    g_main_executed = 0;
    pthread_mutex_unlock(&g_out_lock);

    jav_android_dispatch_lifecycle(JAV_AND_EV_CREATE);
    if (jav_fn___jav_main) {
        __android_log_print(ANDROID_LOG_INFO, "JAV", "Executing native ARM64 jav_fn___jav_main()...");
        int64_t rc = jav_fn___jav_main();
        g_main_executed = 1;
        __android_log_print(ANDROID_LOG_INFO, "JAV", "jav_fn___jav_main() exited with rc=%lld", (long long)rc);
    } else {
        const char *msg = "Native libjav_app.so loaded (no user entry symbol linked).\n";
        jav_android_append_output(msg, (int64_t)strlen(msg));
        __android_log_print(ANDROID_LOG_INFO, "JAV", "%s", msg);
    }
}

static void jni_on_start(JNIEnv *env, jclass cls)   { (void)env; (void)cls; jav_android_dispatch_lifecycle(JAV_AND_EV_START); }
static void jni_on_resume(JNIEnv *env, jclass cls)  { (void)env; (void)cls; jav_android_dispatch_lifecycle(JAV_AND_EV_RESUME); }
static void jni_on_pause(JNIEnv *env, jclass cls)   { (void)env; (void)cls; jav_android_dispatch_lifecycle(JAV_AND_EV_PAUSE); }
static void jni_on_stop(JNIEnv *env, jclass cls)    { (void)env; (void)cls; jav_android_dispatch_lifecycle(JAV_AND_EV_STOP); }
static void jni_on_restart(JNIEnv *env, jclass cls) { (void)env; (void)cls; jav_android_dispatch_lifecycle(JAV_AND_EV_RESTART); }

static void jni_on_destroy(JNIEnv *env, jclass cls) {
    (void)cls;
    jav_android_dispatch_lifecycle(JAV_AND_EV_DESTROY);
    if (g_activity_global && env) {
        (*env)->DeleteGlobalRef(env, g_activity_global);
        g_activity_global = NULL;
    }
    if (g_main_executed) {
        jav_rt_shutdown();
        g_main_executed = 0;
    }
    jav_android_shutdown();
}

static void jni_dispatch_click(JNIEnv *env, jclass cls, jlong handle_id) {
    (void)env; (void)cls;
    pthread_mutex_lock(&g_out_lock);
    g_click_count++;
    int64_t cc = g_click_count;
    pthread_mutex_unlock(&g_out_lock);
    int fired = jav_android_trigger_widget_cb((int64_t)handle_id, invoke_jav_closure0);
    __android_log_print(ANDROID_LOG_INFO, "JAV", "Native click handle=%lld count=%lld jav_cb=%d",
                        (long long)handle_id, (long long)cc, fired);
}

static void jni_run_dispatch(JNIEnv *env, jclass cls) {
    (void)env; (void)cls;
    while (jav_android_run_next_dispatch(invoke_jav_closure0)) {}
}

static jstring jni_get_output_log(JNIEnv *env, jclass cls) {
    (void)cls;
    pthread_mutex_lock(&g_out_lock);
    jstring res = (*env)->NewStringUTF(env, g_out_buf);
    pthread_mutex_unlock(&g_out_lock);
    return res;
}

static jlong jni_get_click_count(JNIEnv *env, jclass cls) {
    (void)env; (void)cls;
    pthread_mutex_lock(&g_out_lock);
    jlong cc = (jlong)g_click_count;
    pthread_mutex_unlock(&g_out_lock);
    return cc;
}

static const JNINativeMethod g_jav_methods[] = {
    { "javOnCreate",      "(L" JAV_ANDROID_ACTIVITY_CLASS ";)V", (void *)jni_on_create },
    { "javOnStart",       "()V",                                 (void *)jni_on_start },
    { "javOnResume",      "()V",                                 (void *)jni_on_resume },
    { "javOnPause",       "()V",                                 (void *)jni_on_pause },
    { "javOnStop",        "()V",                                 (void *)jni_on_stop },
    { "javOnRestart",     "()V",                                 (void *)jni_on_restart },
    { "javOnDestroy",     "()V",                                 (void *)jni_on_destroy },
    { "javDispatchClick", "(J)V",                                (void *)jni_dispatch_click },
    { "javRunDispatch",   "()V",                                 (void *)jni_run_dispatch },
    { "javGetOutputLog",  "()Ljava/lang/String;",                (void *)jni_get_output_log },
    { "javGetClickCount", "()J",                                 (void *)jni_get_click_count },
};

JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *reserved) {
    (void)reserved;
    g_jvm = vm;
    JNIEnv *env = NULL;
    if ((*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6) != JNI_OK || !env) {
        return JNI_ERR;
    }
    jclass cls = (*env)->FindClass(env, JAV_ANDROID_ACTIVITY_CLASS);
    if (!cls) {
        __android_log_print(ANDROID_LOG_ERROR, "JAV", "Failed to find class %s", JAV_ANDROID_ACTIVITY_CLASS);
        return JNI_ERR;
    }
    if ((*env)->RegisterNatives(env, cls, g_jav_methods, (jint)(sizeof(g_jav_methods) / sizeof(g_jav_methods[0]))) < 0) {
        __android_log_print(ANDROID_LOG_ERROR, "JAV", "RegisterNatives failed for %s", JAV_ANDROID_ACTIVITY_CLASS);
        (*env)->DeleteLocalRef(env, cls);
        return JNI_ERR;
    }
    g_activity_cls_global = (jclass)(*env)->NewGlobalRef(env, cls);
    g_mid_create_view   = (*env)->GetMethodID(env, cls, "createView",           "(JILjava/lang/String;)V");
    g_mid_add_view      = (*env)->GetMethodID(env, cls, "addViewToParent",      "(JJ)V");
    g_mid_remove_view   = (*env)->GetMethodID(env, cls, "removeViewFromParent", "(JJ)V");
    g_mid_set_content   = (*env)->GetMethodID(env, cls, "setRootView",          "(J)V");
    g_mid_set_text      = (*env)->GetMethodID(env, cls, "setViewText",          "(JLjava/lang/String;)V");
    g_mid_get_text      = (*env)->GetMethodID(env, cls, "getViewText",          "(J)Ljava/lang/String;");
    g_mid_set_visible   = (*env)->GetMethodID(env, cls, "setViewVisible",       "(JZ)V");
    g_mid_set_enabled   = (*env)->GetMethodID(env, cls, "setViewEnabled",       "(JZ)V");
    g_mid_set_padding   = (*env)->GetMethodID(env, cls, "setViewPadding",       "(JI)V");
    g_mid_set_size      = (*env)->GetMethodID(env, cls, "setViewSize",          "(JII)V");
    g_mid_set_style     = (*env)->GetMethodID(env, cls, "setViewStyle",         "(JLjava/lang/String;Ljava/lang/String;I)V");
    g_mid_destroy_view  = (*env)->GetMethodID(env, cls, "destroyView",          "(J)V");
    g_mid_post_dispatch = (*env)->GetMethodID(env, cls, "postUiDispatch",       "()V");
    (*env)->DeleteLocalRef(env, cls);
    check_jni_exc(env, "GetMethodID cache");
    jav_android_init();
    __android_log_print(ANDROID_LOG_INFO, "JAV", "JNI_OnLoad complete (Android ABI v%d, RegisterNatives OK)", JAV_ANDROID_ABI_VERSION);
    return JNI_VERSION_1_6;
}

JNIEXPORT void JNICALL JNI_OnUnload(JavaVM *vm, void *reserved) {
    (void)reserved;
    if (vm) {
        JNIEnv *env = NULL;
        if ((*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6) == JNI_OK && env) {
            if (g_activity_global) { (*env)->DeleteGlobalRef(env, g_activity_global); g_activity_global = NULL; }
            if (g_activity_cls_global) { (*env)->DeleteGlobalRef(env, g_activity_cls_global); g_activity_cls_global = NULL; }
        }
    }
    jav_android_shutdown();
    g_jvm = NULL;
}
#else
static void jni_create_view(int64_t id, int kind, const char *text) { (void)id; (void)kind; (void)text; }
static void jni_add_view(int64_t p, int64_t c) { (void)p; (void)c; }
static void jni_remove_view(int64_t p, int64_t c) { (void)p; (void)c; }
static void jni_set_content(int64_t r) { (void)r; }
static void jni_set_text(int64_t id, const char *t) { (void)id; (void)t; }
static JavStr *jni_get_text(int64_t id) { (void)id; return jav_rt_str_from_cstr(""); }
static void jni_set_visible(int64_t id, int v) { (void)id; (void)v; }
static void jni_set_enabled(int64_t id, int e) { (void)id; (void)e; }
static void jni_set_padding(int64_t id, int p) { (void)id; (void)p; }
static void jni_set_size(int64_t id, int w, int h) { (void)id; (void)w; (void)h; }
static void jni_set_style(int64_t id, const char *bg, const char *fg, int sp) { (void)id; (void)bg; (void)fg; (void)sp; }
static void jni_destroy_view(int64_t id) { (void)id; }
static void jni_post_dispatch(void) {}
#endif

/* ---------- JAV-Facing Android UI & Lifecycle Runtime API ---------- */

static int64_t make_and_widget(int kind, const char *text, const char *f, int64_t l) {
    if (!require_and_ui_thread(f, l)) return 0;
    int64_t id = jav_android_widget_alloc(kind);
    if (!id) {
        jav_rt_panic_typed("AndroidUIError", "Failed to allocate native Android widget handle.", f, l);
        return 0;
    }
    jni_create_view(id, kind, text ? text : "");
    return id;
}

int64_t jav_rt_and_ui_text(JavStr *t, const char *f, int64_t l)      { return make_and_widget(JAV_AND_W_TEXT, t ? t->data : "", f, l); }
int64_t jav_rt_and_ui_button(JavStr *t, const char *f, int64_t l)    { return make_and_widget(JAV_AND_W_BUTTON, t ? t->data : "Button", f, l); }
int64_t jav_rt_and_ui_input(JavStr *h, const char *f, int64_t l)     { return make_and_widget(JAV_AND_W_INPUT, h ? h->data : "", f, l); }
int64_t jav_rt_and_ui_multiline(JavStr *h, const char *f, int64_t l) { return make_and_widget(JAV_AND_W_MULTILINE, h ? h->data : "", f, l); }
int64_t jav_rt_and_ui_checkbox(JavStr *t, const char *f, int64_t l)  { return make_and_widget(JAV_AND_W_CHECKBOX, t ? t->data : "", f, l); }
int64_t jav_rt_and_ui_switch(JavStr *t, const char *f, int64_t l)    { return make_and_widget(JAV_AND_W_SWITCH, t ? t->data : "", f, l); }
int64_t jav_rt_and_ui_radio(JavStr *t, const char *f, int64_t l)     { return make_and_widget(JAV_AND_W_RADIO, t ? t->data : "", f, l); }
int64_t jav_rt_and_ui_image(JavStr *p, const char *f, int64_t l)     { return make_and_widget(JAV_AND_W_IMAGE, p ? p->data : "", f, l); }
int64_t jav_rt_and_ui_scroll(const char *f, int64_t l)               { return make_and_widget(JAV_AND_W_SCROLL, "", f, l); }

int64_t jav_rt_and_ui_spacer(int64_t size_dp, const char *f, int64_t l) {
    int64_t id = make_and_widget(JAV_AND_W_SPACER, "", f, l);
    if (id && size_dp > 0) jni_set_size(id, (int)size_dp, (int)size_dp);
    return id;
}

int64_t jav_rt_and_ui_panel(int64_t pad_dp, const char *f, int64_t l) {
    int64_t id = make_and_widget(JAV_AND_W_PANEL, "", f, l);
    if (id && pad_dp > 0) jni_set_padding(id, (int)pad_dp);
    return id;
}

int64_t jav_rt_and_ui_vertical(int64_t pad_dp, const char *f, int64_t l) {
    int64_t id = make_and_widget(JAV_AND_W_VERTICAL, "", f, l);
    if (id && pad_dp > 0) jni_set_padding(id, (int)pad_dp);
    return id;
}

int64_t jav_rt_and_ui_horizontal(int64_t pad_dp, const char *f, int64_t l) {
    int64_t id = make_and_widget(JAV_AND_W_HORIZONTAL, "", f, l);
    if (id && pad_dp > 0) jni_set_padding(id, (int)pad_dp);
    return id;
}

static int check_and_handle(int64_t id, const char *f, int64_t l) {
    if (!require_and_ui_thread(f, l)) return 0;
    if (!jav_android_widget_is_alive(id)) {
        jav_rt_panic_typed("AndroidUIError", "Invalid, stale, or destroyed Android widget handle.", f, l);
        return 0;
    }
    return 1;
}

int64_t jav_rt_and_ui_add(int64_t p, int64_t c, const char *f, int64_t l) {
    if (!check_and_handle(p, f, l) || !check_and_handle(c, f, l)) return 0;
    jni_add_view(p, c);
    return 1;
}

int64_t jav_rt_and_ui_remove(int64_t p, int64_t c, const char *f, int64_t l) {
    if (!check_and_handle(p, f, l) || !check_and_handle(c, f, l)) return 0;
    jni_remove_view(p, c);
    return 1;
}

int64_t jav_rt_and_ui_set_content(int64_t r, const char *f, int64_t l) {
    if (!check_and_handle(r, f, l)) return 0;
    jni_set_content(r);
    return 1;
}

int64_t jav_rt_and_ui_set_text(int64_t id, JavStr *t, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return 0;
    jni_set_text(id, t ? t->data : "");
    return 1;
}

JavStr *jav_rt_and_ui_get_text(int64_t id, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return jav_rt_str_from_cstr("");
    return jni_get_text(id);
}

int64_t jav_rt_and_ui_set_visible(int64_t id, int64_t vis, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return 0;
    jni_set_visible(id, vis ? 1 : 0);
    return 1;
}

int64_t jav_rt_and_ui_set_enabled(int64_t id, int64_t en, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return 0;
    jni_set_enabled(id, en ? 1 : 0);
    return 1;
}

int64_t jav_rt_and_ui_set_padding(int64_t id, int64_t pad, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return 0;
    if (pad < 0 || pad > 2000) {
        jav_rt_panic_typed("AndroidUIError", "Padding must be between 0 and 2000 dp.", f, l);
        return 0;
    }
    jni_set_padding(id, (int)pad);
    return 1;
}

int64_t jav_rt_and_ui_set_size(int64_t id, int64_t w, int64_t h, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return 0;
    if (w < -2 || h < -2 || w > 16384 || h > 16384) {
        jav_rt_panic_typed("AndroidUIError", "Invalid Android view dimensions.", f, l);
        return 0;
    }
    jni_set_size(id, (int)w, (int)h);
    return 1;
}

int64_t jav_rt_and_ui_set_style(int64_t id, JavStr *bg, JavStr *fg, int64_t sp, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return 0;
    jni_set_style(id, bg ? bg->data : "", fg ? fg->data : "", (int)sp);
    return 1;
}

int64_t jav_rt_and_ui_destroy(int64_t id, const char *f, int64_t l) {
    if (!require_and_ui_thread(f, l)) return 0;
    int ok = jav_android_widget_destroy(id);
    if (ok) jni_destroy_view(id);
    return ok ? 1 : 0;
}

int64_t jav_rt_and_ui_is_alive(int64_t id) {
    return jav_android_widget_is_alive(id) ? 1 : 0;
}

int64_t jav_rt_and_ui_on_click(int64_t id, JavClosure *cb, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return 0;
    if (!cb) {
        jav_rt_panic_typed("AndroidUIError", "on_click requires a valid JAV callback closure.", f, l);
        return 0;
    }
    jav_rt_closure_retain(cb);
    if (!jav_android_set_widget_cb(id, cb, release_closure_void)) {
        jav_rt_closure_release(cb);
        return 0;
    }
    return 1;
}

int64_t jav_rt_and_ui_remove_click(int64_t id, const char *f, int64_t l) {
    if (!check_and_handle(id, f, l)) return 0;
    return jav_android_clear_widget_cb(id) ? 1 : 0;
}

int64_t jav_rt_and_ui_dispatch(JavClosure *cb, const char *f, int64_t l) {
    if (!cb) {
        jav_rt_panic_typed("AndroidUIError", "dispatch requires a valid JAV callback closure.", f, l);
        return 0;
    }
    jav_rt_closure_retain(cb);
    if (!jav_android_enqueue_dispatch(cb, release_closure_void)) {
        return 0;
    }
    jni_post_dispatch();
    return 1;
}

int64_t jav_rt_and_on_lifecycle(int64_t ev_kind, JavClosure *cb, const char *f, int64_t l) {
    if (ev_kind < JAV_AND_EV_CREATE || ev_kind > JAV_AND_EV_DESTROY || !cb) {
        jav_rt_panic_typed("AndroidLifecycleError", "Invalid lifecycle event kind or callback.", f, l);
        return 0;
    }
    pthread_mutex_lock(&g_and_lock);
    JavClosure *old = g_and_jav_lc_cbs[ev_kind];
    jav_rt_closure_retain(cb);
    g_and_jav_lc_cbs[ev_kind] = cb;
    pthread_mutex_unlock(&g_and_lock);
    if (old) jav_rt_closure_release(old);
    return 1;
}

int64_t jav_rt_and_on_create(JavClosure *cb, const char *f, int64_t l)  { return jav_rt_and_on_lifecycle(JAV_AND_EV_CREATE, cb, f, l); }
int64_t jav_rt_and_on_start(JavClosure *cb, const char *f, int64_t l)   { return jav_rt_and_on_lifecycle(JAV_AND_EV_START, cb, f, l); }
int64_t jav_rt_and_on_resume(JavClosure *cb, const char *f, int64_t l)  { return jav_rt_and_on_lifecycle(JAV_AND_EV_RESUME, cb, f, l); }
int64_t jav_rt_and_on_pause(JavClosure *cb, const char *f, int64_t l)   { return jav_rt_and_on_lifecycle(JAV_AND_EV_PAUSE, cb, f, l); }
int64_t jav_rt_and_on_stop(JavClosure *cb, const char *f, int64_t l)    { return jav_rt_and_on_lifecycle(JAV_AND_EV_STOP, cb, f, l); }
int64_t jav_rt_and_on_destroy(JavClosure *cb, const char *f, int64_t l) { return jav_rt_and_on_lifecycle(JAV_AND_EV_DESTROY, cb, f, l); }
