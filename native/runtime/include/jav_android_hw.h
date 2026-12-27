#ifndef JAV_ANDROID_HW_H
#define JAV_ANDROID_HW_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * JAV v1.9.0 Android Hardware, Permissions, Sensors, Location, Camera & Device Services ABI.
 *
 * Extends Android ABI v4 -> v5 (additive; Linux ABI remains v9).
 * Uses generation-tagged 64-bit opaque handles ((gen << 32) | (slot + 1)) to reject
 * stale, destroyed, or double-closed camera, sensor, and location handles.
 *
 * Lock discipline: NEVER hold hardware registry mutexes while invoking JAV closures
 * or calling back into Android JNI framework methods.
 */

/* Permission states */
#define JAV_PERM_UNKNOWN            0
#define JAV_PERM_GRANTED            1
#define JAV_PERM_DENIED             2
#define JAV_PERM_PERMANENTLY_DENIED 3

/* Standard Android permission short names */
#define JAV_PERM_CAMERA             "camera"
#define JAV_PERM_MICROPHONE         "microphone"
#define JAV_PERM_FINE_LOCATION      "fine_location"
#define JAV_PERM_COARSE_LOCATION    "coarse_location"
#define JAV_PERM_NOTIFICATIONS      "notifications"
#define JAV_PERM_ACTIVITY_RECOG     "activity_recognition"
#define JAV_PERM_BLUETOOTH          "bluetooth"

/* Host-testable hardware lifecycle & handle API */
int      jav_android_hw_init(void);
void     jav_android_hw_on_pause(void);
void     jav_android_hw_on_stop(void);
void     jav_android_hw_on_resume(void);
void     jav_android_hw_shutdown(void);

int      jav_android_perm_state_set(const char *name, int state);
int      jav_android_perm_state_get(const char *name);
int      jav_android_perm_can_request(const char *name);
void     jav_android_perm_mark_requested(const char *name);

int64_t  jav_android_sensor_handle_alloc(int sensor_type, int interval_ms);
int      jav_android_sensor_handle_alive(int64_t handle_id);
int      jav_android_sensor_handle_set_active(int64_t handle_id, int active, int interval_ms);
int      jav_android_sensor_handle_close(int64_t handle_id);
int      jav_android_sensor_live_count(void);
int      jav_android_sensor_active_count(void);

int64_t  jav_android_cam_handle_alloc(const char *cam_id);
int      jav_android_cam_handle_alive(int64_t handle_id);
int      jav_android_cam_handle_set_preview(int64_t handle_id, int on);
int      jav_android_cam_handle_set_flash(int64_t handle_id, int on);
int      jav_android_cam_handle_close(int64_t handle_id);
int      jav_android_cam_live_count(void);

int64_t  jav_android_loc_handle_alloc(int interval_ms);
int      jav_android_loc_handle_alive(int64_t handle_id);
int      jav_android_loc_handle_close(int64_t handle_id);
int      jav_android_loc_live_count(void);

/* JAV-facing runtime API (called by ARM64 codegen via module_registry.py) */
typedef struct JavStr JavStr;
typedef struct JavDict JavDict;
typedef struct JavList JavList;

/* android_permissions */
int64_t  jav_rt_and_perm_state(JavStr *name);
int64_t  jav_rt_and_perm_is_granted(JavStr *name);
int64_t  jav_rt_and_perm_request(JavStr *name, const char *filename, int64_t line);

/* android_device */
JavDict *jav_rt_and_device_info(void);
JavDict *jav_rt_and_device_battery(void);
int64_t  jav_rt_and_device_sdk(void);
int64_t  jav_rt_and_device_battery_percent(void);
int64_t  jav_rt_and_device_is_charging(void);
JavStr  *jav_rt_and_device_model(void);
JavStr  *jav_rt_and_device_manufacturer(void);
JavStr  *jav_rt_and_device_android_version(void);
JavStr  *jav_rt_and_device_abi(void);

/* android_sensors */
JavList *jav_rt_and_sensor_list(void);
int64_t  jav_rt_and_sensor_available(JavStr *sensor_type);
int64_t  jav_rt_and_sensor_open(JavStr *sensor_type, const char *filename, int64_t line);
int64_t  jav_rt_and_sensor_start(int64_t handle_id, int64_t interval_ms, const char *filename, int64_t line);
int64_t  jav_rt_and_sensor_stop(int64_t handle_id, const char *filename, int64_t line);
JavDict *jav_rt_and_sensor_read(int64_t handle_id, const char *filename, int64_t line);
int64_t  jav_rt_and_sensor_close(int64_t handle_id);
int64_t  jav_rt_and_sensor_is_alive(int64_t handle_id);

/* android_location */
int64_t  jav_rt_and_loc_has_permission(void);
int64_t  jav_rt_and_loc_available(void);
JavDict *jav_rt_and_loc_last_known(const char *filename, int64_t line);
int64_t  jav_rt_and_loc_start(int64_t interval_ms, const char *filename, int64_t line);
int64_t  jav_rt_and_loc_stop(int64_t handle_id);

/* android_camera */
int64_t  jav_rt_and_cam_available(void);
JavList *jav_rt_and_cam_devices(void);
int64_t  jav_rt_and_cam_open(JavStr *cam_id, const char *filename, int64_t line);
int64_t  jav_rt_and_cam_start_preview(int64_t handle_id, const char *filename, int64_t line);
int64_t  jav_rt_and_cam_stop_preview(int64_t handle_id, const char *filename, int64_t line);
int64_t  jav_rt_and_cam_set_flash(int64_t handle_id, int64_t on, const char *filename, int64_t line);
JavStr  *jav_rt_and_cam_capture(int64_t handle_id, JavStr *out_path, const char *filename, int64_t line);
int64_t  jav_rt_and_cam_close(int64_t handle_id);
int64_t  jav_rt_and_cam_is_alive(int64_t handle_id);

/* android_notify */
int64_t  jav_rt_and_notify_channel(JavStr *ch_id, JavStr *ch_name, const char *filename, int64_t line);
int64_t  jav_rt_and_notify_show(int64_t notif_id, JavStr *ch_id, JavStr *title, JavStr *body, const char *filename, int64_t line);
int64_t  jav_rt_and_notify_cancel(int64_t notif_id);

#ifdef __cplusplus
}
#endif

#endif
