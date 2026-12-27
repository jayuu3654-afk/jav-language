#ifndef JAV_ANDROID_H
#define JAV_ANDROID_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * JAV v1.5.0 Android Runtime & JNI Bridge Contract
 *
 * Separate from Linux Qt6 desktop backend (`jav_gui.h`).
 * Compiles natively for `arm64-v8a` when Android NDK is installed, and exposes
 * host-testable lifecycle/handle state machine logic on Linux x86-64.
 *
 * Linux ABI remains v9 (zero breaking changes to Linux/Qt executables).
 */

#define JAV_ANDROID_ABI_VERSION 1

/* Lifecycle states (strict ordering) */
#define JAV_AND_STATE_NONE      0
#define JAV_AND_STATE_CREATED   1
#define JAV_AND_STATE_STARTED   2
#define JAV_AND_STATE_RESUMED   3
#define JAV_AND_STATE_PAUSED    4
#define JAV_AND_STATE_STOPPED   5
#define JAV_AND_STATE_DESTROYED 6

/* Lifecycle callback event kinds */
#define JAV_AND_EV_CREATE   1
#define JAV_AND_EV_START    2
#define JAV_AND_EV_RESUME   3
#define JAV_AND_EV_PAUSE    4
#define JAV_AND_EV_STOP     5
#define JAV_AND_EV_RESTART  6
#define JAV_AND_EV_DESTROY  7

/* Android UI Widget kinds (native Android Views via JNI — NO WebView) */
#define JAV_AND_W_TEXT        1
#define JAV_AND_W_BUTTON      2
#define JAV_AND_W_INPUT       3
#define JAV_AND_W_MULTILINE   4
#define JAV_AND_W_CHECKBOX    5
#define JAV_AND_W_RADIO       6
#define JAV_AND_W_SWITCH      7
#define JAV_AND_W_DROPDOWN    8
#define JAV_AND_W_SLIDER      9
#define JAV_AND_W_PROGRESS    10
#define JAV_AND_W_IMAGE       11
#define JAV_AND_W_SCROLL      12
#define JAV_AND_W_VERTICAL    13
#define JAV_AND_W_HORIZONTAL  14
#define JAV_AND_W_GRID        15
#define JAV_AND_W_LIST        16
#define JAV_AND_W_CARD        17
#define JAV_AND_W_TOOLBAR     18
#define JAV_AND_W_TABS        19
#define JAV_AND_W_DIALOG      20
#define JAV_AND_W_BOTTOM_NAV  21

typedef void (*JavAndroidLifecycleCb)(int event_kind, void *user_ctx);

/* Host-testable lifecycle & UI handle registry */
int      jav_android_abi_version(void);
int      jav_android_init(void);
int      jav_android_is_initialized(void);
int      jav_android_lifecycle_state(void);
int      jav_android_set_lifecycle_cb(int event_kind, JavAndroidLifecycleCb cb, void *user_ctx);
int      jav_android_dispatch_lifecycle(int event_kind);
int64_t  jav_android_widget_alloc(int kind);
int      jav_android_widget_is_alive(int64_t handle_id);
int      jav_android_widget_kind(int64_t handle_id);
int      jav_android_widget_destroy(int64_t handle_id);
int      jav_android_live_widget_count(void);
void     jav_android_shutdown(void);

#ifdef __cplusplus
}
#endif

#endif
