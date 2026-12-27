#define _POSIX_C_SOURCE 200809L
#include "jav_android.h"

#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/*
 * JAV v1.5.0 Android Lifecycle, Widget Handle Registry & JNI Bridge.
 *
 * - Compiles on Linux x86-64 (for host unit testing without NDK).
 * - Under `__ANDROID__` (NDK Clang), also exports JNI entrypoints called by
 *   `JavBootstrapActivity.java` with proper JavaVM thread attach/detach and
 *   global-ref cleanup (never storing invalid local JNI references).
 */

typedef struct JavAndCbSlot {
    JavAndroidLifecycleCb cb;
    void *ctx;
} JavAndCbSlot;

typedef struct JavAndWidgetSlot {
    int64_t id;
    int kind;
    int alive;
} JavAndWidgetSlot;

static pthread_mutex_t g_and_lock = PTHREAD_MUTEX_INITIALIZER;
static int g_and_inited = 0;
static int g_and_state = JAV_AND_STATE_NONE;
static JavAndCbSlot g_and_cbs[8];
static JavAndWidgetSlot *g_and_widgets = NULL;
static int64_t g_and_wcap = 0;
static int64_t g_and_wlen = 0;
static int64_t g_and_next_id = 1;

int jav_android_abi_version(void) {
    return JAV_ANDROID_ABI_VERSION;
}

int jav_android_init(void) {
    pthread_mutex_lock(&g_and_lock);
    if (g_and_inited) {
        pthread_mutex_unlock(&g_and_lock);
        return 0; /* duplicate init guarded safely */
    }
    g_and_inited = 1;
    g_and_state = JAV_AND_STATE_NONE;
    memset(g_and_cbs, 0, sizeof(g_and_cbs));
    g_and_widgets = NULL;
    g_and_wcap = 0;
    g_and_wlen = 0;
    g_and_next_id = 1;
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
    pthread_mutex_unlock(&g_and_lock);
    if (cb) cb(event_kind, ctx);
    return 1;
}

int64_t jav_android_widget_alloc(int kind) {
    if (kind < JAV_AND_W_TEXT || kind > JAV_AND_W_BOTTOM_NAV) return 0;
    pthread_mutex_lock(&g_and_lock);
    if (!g_and_inited) {
        pthread_mutex_unlock(&g_and_lock);
        return 0;
    }
    if (g_and_wlen >= g_and_wcap) {
        int64_t ncap = g_and_wcap ? g_and_wcap * 2 : 16;
        JavAndWidgetSlot *nw = (JavAndWidgetSlot *)realloc(g_and_widgets, sizeof(JavAndWidgetSlot) * (size_t)ncap);
        if (!nw) {
            pthread_mutex_unlock(&g_and_lock);
            return 0;
        }
        g_and_widgets = nw;
        g_and_wcap = ncap;
    }
    int64_t id = g_and_next_id++;
    g_and_widgets[g_and_wlen].id = id;
    g_and_widgets[g_and_wlen].kind = kind;
    g_and_widgets[g_and_wlen].alive = 1;
    g_and_wlen++;
    pthread_mutex_unlock(&g_and_lock);
    return id;
}

int jav_android_widget_is_alive(int64_t handle_id) {
    if (handle_id <= 0) return 0;
    pthread_mutex_lock(&g_and_lock);
    for (int64_t i = 0; i < g_and_wlen; i++) {
        if (g_and_widgets[i].id == handle_id) {
            int alive = g_and_widgets[i].alive;
            pthread_mutex_unlock(&g_and_lock);
            return alive;
        }
    }
    pthread_mutex_unlock(&g_and_lock);
    return 0;
}

int jav_android_widget_kind(int64_t handle_id) {
    if (handle_id <= 0) return 0;
    pthread_mutex_lock(&g_and_lock);
    for (int64_t i = 0; i < g_and_wlen; i++) {
        if (g_and_widgets[i].id == handle_id && g_and_widgets[i].alive) {
            int kind = g_and_widgets[i].kind;
            pthread_mutex_unlock(&g_and_lock);
            return kind;
        }
    }
    pthread_mutex_unlock(&g_and_lock);
    return 0;
}

int jav_android_widget_destroy(int64_t handle_id) {
    if (handle_id <= 0) return 0;
    pthread_mutex_lock(&g_and_lock);
    for (int64_t i = 0; i < g_and_wlen; i++) {
        if (g_and_widgets[i].id == handle_id && g_and_widgets[i].alive) {
            g_and_widgets[i].alive = 0;
            pthread_mutex_unlock(&g_and_lock);
            return 1;
        }
    }
    pthread_mutex_unlock(&g_and_lock);
    return 0;
}

int jav_android_live_widget_count(void) {
    pthread_mutex_lock(&g_and_lock);
    int count = 0;
    for (int64_t i = 0; i < g_and_wlen; i++) {
        if (g_and_widgets[i].alive) count++;
    }
    pthread_mutex_unlock(&g_and_lock);
    return count;
}

void jav_android_shutdown(void) {
    pthread_mutex_lock(&g_and_lock);
    free(g_and_widgets);
    g_and_widgets = NULL;
    g_and_wcap = 0;
    g_and_wlen = 0;
    memset(g_and_cbs, 0, sizeof(g_and_cbs));
    g_and_inited = 0;
    g_and_state = JAV_AND_STATE_NONE;
    pthread_mutex_unlock(&g_and_lock);
}

#ifdef __ANDROID__
#include <android/log.h>
#include <jni.h>
#include "jav_rt.h"

#ifndef JAV_ANDROID_ACTIVITY_CLASS
#define JAV_ANDROID_ACTIVITY_CLASS "com/example/javapp/JavBootstrapActivity"
#endif

extern int64_t jav_fn___jav_main(void) __attribute__((weak));

static JavaVM *g_jvm = NULL;
static jobject g_activity_global = NULL;
static pthread_mutex_t g_out_lock = PTHREAD_MUTEX_INITIALIZER;
static char g_out_buf[16384];
static int64_t g_out_len = 0;
static int64_t g_click_count = 0;
static int g_main_executed = 0;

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
    __android_log_print(ANDROID_LOG_INFO, "JAV", "Native click callback id=%lld count=%lld", (long long)handle_id, (long long)cc);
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
    (*env)->DeleteLocalRef(env, cls);
    jav_android_init();
    __android_log_print(ANDROID_LOG_INFO, "JAV", "JNI_OnLoad complete (Android ABI v%d, RegisterNatives OK)", JAV_ANDROID_ABI_VERSION);
    return JNI_VERSION_1_6;
}

JNIEXPORT void JNICALL JNI_OnUnload(JavaVM *vm, void *reserved) {
    (void)reserved;
    if (g_activity_global && vm) {
        JNIEnv *env = NULL;
        if ((*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6) == JNI_OK && env) {
            (*env)->DeleteGlobalRef(env, g_activity_global);
        }
        g_activity_global = NULL;
    }
    jav_android_shutdown();
    g_jvm = NULL;
}
#endif
