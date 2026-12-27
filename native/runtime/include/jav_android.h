#ifndef JAV_ANDROID_H
#define JAV_ANDROID_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * JAV v1.7.0 Android Runtime, Native UI Handle Registry & JNI Bridge Contract
 *
 * Separate from Linux Qt6 desktop backend (`jav_gui.h`).
 * Linux ABI remains v9 (zero breaking changes to Linux/Qt executables).
 * Android ABI is v3 (adds generation-tagged handles, closure callback retention,
 * UI-thread dispatch queue, and native Android View JNI bridge).
 */

#define JAV_ANDROID_ABI_VERSION 4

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
#define JAV_AND_W_SPACER      22
#define JAV_AND_W_PANEL       23

typedef void (*JavAndroidLifecycleCb)(int event_kind, void *user_ctx);
typedef struct JavClosure JavClosure;
typedef struct JavStr JavStr;

/* Host-testable lifecycle & generation-tagged widget handle registry */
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
int      jav_android_set_widget_cb(int64_t handle_id, void *cb_ptr, void (*release_fn)(void *));
void    *jav_android_get_widget_cb(int64_t handle_id);
int      jav_android_clear_widget_cb(int64_t handle_id);
int      jav_android_trigger_widget_cb(int64_t handle_id, void (*invoke_fn)(void *));
int64_t  jav_android_enqueue_dispatch(void *cb_ptr, void (*release_fn)(void *));
int      jav_android_run_next_dispatch(void (*invoke_fn)(void *));
int      jav_android_pending_dispatch_count(void);
void     jav_android_shutdown(void);

/* JAV-facing native Android UI & lifecycle runtime API (called by ARM64 codegen) */
int64_t  jav_rt_and_ui_text(JavStr *text, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_button(JavStr *text, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_input(JavStr *hint, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_multiline(JavStr *hint, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_checkbox(JavStr *text, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_switch(JavStr *text, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_radio(JavStr *text, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_image(JavStr *path, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_scroll(const char *filename, int64_t line);
int64_t  jav_rt_and_ui_spacer(int64_t size_dp, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_panel(int64_t padding_dp, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_vertical(int64_t padding_dp, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_horizontal(int64_t padding_dp, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_add(int64_t parent_id, int64_t child_id, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_remove(int64_t parent_id, int64_t child_id, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_set_content(int64_t root_id, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_set_text(int64_t handle_id, JavStr *text, const char *filename, int64_t line);
JavStr  *jav_rt_and_ui_get_text(int64_t handle_id, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_set_visible(int64_t handle_id, int64_t visible, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_set_enabled(int64_t handle_id, int64_t enabled, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_set_padding(int64_t handle_id, int64_t pad_dp, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_set_size(int64_t handle_id, int64_t w_dp, int64_t h_dp, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_set_style(int64_t handle_id, JavStr *bg_hex, JavStr *fg_hex, int64_t text_sp, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_destroy(int64_t handle_id, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_is_alive(int64_t handle_id);
int64_t  jav_rt_and_ui_on_click(int64_t handle_id, JavClosure *cb, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_remove_click(int64_t handle_id, const char *filename, int64_t line);
int64_t  jav_rt_and_ui_dispatch(JavClosure *cb, const char *filename, int64_t line);
int64_t  jav_rt_and_is_ui_thread(void);
int64_t  jav_rt_and_lifecycle_state(void);
int64_t  jav_rt_and_on_lifecycle(int64_t ev_kind, JavClosure *cb, const char *filename, int64_t line);
int64_t  jav_rt_and_on_create(JavClosure *cb, const char *filename, int64_t line);
int64_t  jav_rt_and_on_start(JavClosure *cb, const char *filename, int64_t line);
int64_t  jav_rt_and_on_resume(JavClosure *cb, const char *filename, int64_t line);
int64_t  jav_rt_and_on_pause(JavClosure *cb, const char *filename, int64_t line);
int64_t  jav_rt_and_on_stop(JavClosure *cb, const char *filename, int64_t line);
int64_t  jav_rt_and_on_destroy(JavClosure *cb, const char *filename, int64_t line);

#ifdef __cplusplus
}
#endif

#endif
