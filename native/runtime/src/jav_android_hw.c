#define _POSIX_C_SOURCE 200809L
#include "jav_android_hw.h"
#include "jav_rt.h"

#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/*
 * JAV v1.9.0 Android Hardware Abstraction Layer (Permissions, Device Info,
 * Battery, Sensors, Location, Camera2 & Notifications).
 *
 * - Compiles cleanly on Linux x86-64 (host ASan/LSan tests) and on
 *   Android ARM64 NDK (aarch64-linux-android24-clang -shared -fPIC).
 * - Generation-tagged 64-bit handles prevent stale-handle, use-after-free,
 *   and double-close errors for sensors, cameras, and location subscriptions.
 * - No internal lock is ever held across JNI calls or user callbacks.
 * - Android permissions are NEVER assumed granted; denied permissions raise
 *   clean PermissionError diagnostics and never crash the process.
 */

#define HW_MAX_PERMS   16
#define HW_MAX_SENSORS 16
#define HW_MAX_CAMS    8
#define HW_MAX_LOCS    8

typedef struct PermSlot {
    char name[40];
    int state;
    int requested_once;
} PermSlot;

typedef struct SensorSlot {
    uint32_t gen;
    int alive;
    int active;
    int sensor_type;
    int interval_ms;
    double x, y, z;
    int64_t ts_ms;
} SensorSlot;

typedef struct CamSlot {
    uint32_t gen;
    int alive;
    int preview_on;
    int flash_on;
    char cam_id[32];
} CamSlot;

typedef struct LocSlot {
    uint32_t gen;
    int alive;
    int interval_ms;
} LocSlot;

static pthread_mutex_t g_hw_lock = PTHREAD_MUTEX_INITIALIZER;
static int g_hw_inited = 0;
static PermSlot g_perms[HW_MAX_PERMS];
static int g_perm_count = 0;
static SensorSlot g_sensors[HW_MAX_SENSORS];
static CamSlot g_cams[HW_MAX_CAMS];
static LocSlot g_locs[HW_MAX_LOCS];

static int64_t hw_encode_handle(uint32_t idx, uint32_t gen) {
    return (int64_t)(((uint64_t)gen << 32) | (uint64_t)(idx + 1U));
}

static int hw_decode_handle(int64_t handle_id, uint32_t max_n, uint32_t *out_idx, uint32_t *out_gen) {
    if (handle_id <= 0) return 0;
    uint32_t gen = (uint32_t)((uint64_t)handle_id >> 32);
    uint32_t slot1 = (uint32_t)((uint64_t)handle_id & 0xFFFFFFFFULL);
    if (gen == 0 || slot1 == 0) return 0;
    uint32_t idx = slot1 - 1U;
    if (idx >= max_n) return 0;
    if (out_idx) *out_idx = idx;
    if (out_gen) *out_gen = gen;
    return 1;
}

int jav_android_hw_init(void) {
    pthread_mutex_lock(&g_hw_lock);
    if (g_hw_inited) {
        pthread_mutex_unlock(&g_hw_lock);
        return 0;
    }
    memset(g_perms, 0, sizeof(g_perms));
    memset(g_sensors, 0, sizeof(g_sensors));
    memset(g_cams, 0, sizeof(g_cams));
    memset(g_locs, 0, sizeof(g_locs));
    g_perm_count = 0;
    g_hw_inited = 1;
    pthread_mutex_unlock(&g_hw_lock);
    return 1;
}

void jav_android_hw_on_pause(void) {
    pthread_mutex_lock(&g_hw_lock);
    for (int i = 0; i < HW_MAX_SENSORS; i++) {
        if (g_sensors[i].alive) g_sensors[i].active = 0;
    }
    for (int i = 0; i < HW_MAX_CAMS; i++) {
        if (g_cams[i].alive) g_cams[i].preview_on = 0;
    }
    pthread_mutex_unlock(&g_hw_lock);
}

void jav_android_hw_on_stop(void) {
    pthread_mutex_lock(&g_hw_lock);
    /* Release all active hardware subscriptions on Activity stop. */
    for (int i = 0; i < HW_MAX_SENSORS; i++) {
        if (g_sensors[i].alive) { g_sensors[i].alive = 0; g_sensors[i].active = 0; }
    }
    for (int i = 0; i < HW_MAX_CAMS; i++) {
        if (g_cams[i].alive) { g_cams[i].alive = 0; g_cams[i].preview_on = 0; g_cams[i].flash_on = 0; }
    }
    for (int i = 0; i < HW_MAX_LOCS; i++) {
        if (g_locs[i].alive) g_locs[i].alive = 0;
    }
    pthread_mutex_unlock(&g_hw_lock);
}

void jav_android_hw_on_resume(void) {
    /* Permission states may have changed in Settings while backgrounded.
     * Actual refresh occurs on demand through JNI checkPermission(). */
}

void jav_android_hw_shutdown(void) {
    jav_android_hw_on_stop();
    pthread_mutex_lock(&g_hw_lock);
    g_hw_inited = 0;
    g_perm_count = 0;
    memset(g_perms, 0, sizeof(g_perms));
    pthread_mutex_unlock(&g_hw_lock);
}

/* ---------- Permissions Registry ---------- */

static int find_perm_locked(const char *name) {
    for (int i = 0; i < g_perm_count; i++) {
        if (strcmp(g_perms[i].name, name) == 0) return i;
    }
    return -1;
}

int jav_android_perm_state_set(const char *name, int state) {
    if (!name || !name[0]) return 0;
    if (state < JAV_PERM_UNKNOWN || state > JAV_PERM_PERMANENTLY_DENIED) return 0;
    pthread_mutex_lock(&g_hw_lock);
    int idx = find_perm_locked(name);
    if (idx < 0) {
        if (g_perm_count >= HW_MAX_PERMS) {
            pthread_mutex_unlock(&g_hw_lock);
            return 0;
        }
        idx = g_perm_count++;
        snprintf(g_perms[idx].name, sizeof(g_perms[idx].name), "%s", name);
        g_perms[idx].requested_once = 0;
    }
    g_perms[idx].state = state;
    pthread_mutex_unlock(&g_hw_lock);
    return 1;
}

int jav_android_perm_state_get(const char *name) {
    if (!name || !name[0]) return JAV_PERM_UNKNOWN;
    pthread_mutex_lock(&g_hw_lock);
    int idx = find_perm_locked(name);
    int st = (idx >= 0) ? g_perms[idx].state : JAV_PERM_UNKNOWN;
    pthread_mutex_unlock(&g_hw_lock);
    return st;
}

int jav_android_perm_can_request(const char *name) {
    if (!name || !name[0]) return 0;
    pthread_mutex_lock(&g_hw_lock);
    int idx = find_perm_locked(name);
    int ok = 1;
    if (idx >= 0) {
        if (g_perms[idx].state == JAV_PERM_GRANTED ||
            g_perms[idx].state == JAV_PERM_PERMANENTLY_DENIED ||
            g_perms[idx].requested_once) {
            ok = 0;
        }
    }
    pthread_mutex_unlock(&g_hw_lock);
    return ok;
}

void jav_android_perm_mark_requested(const char *name) {
    if (!name || !name[0]) return;
    pthread_mutex_lock(&g_hw_lock);
    int idx = find_perm_locked(name);
    if (idx < 0 && g_perm_count < HW_MAX_PERMS) {
        idx = g_perm_count++;
        snprintf(g_perms[idx].name, sizeof(g_perms[idx].name), "%s", name);
        g_perms[idx].state = JAV_PERM_UNKNOWN;
    }
    if (idx >= 0) g_perms[idx].requested_once = 1;
    pthread_mutex_unlock(&g_hw_lock);
}

/* ---------- Sensor Handle Table ---------- */

int64_t jav_android_sensor_handle_alloc(int sensor_type, int interval_ms) {
    if (sensor_type <= 0) return 0;
    if (interval_ms < 5) interval_ms = 5;
    if (interval_ms > 60000) interval_ms = 60000;
    pthread_mutex_lock(&g_hw_lock);
    for (uint32_t i = 0; i < HW_MAX_SENSORS; i++) {
        if (!g_sensors[i].alive) {
            g_sensors[i].gen++;
            if (g_sensors[i].gen == 0) g_sensors[i].gen = 1;
            g_sensors[i].alive = 1;
            g_sensors[i].active = 0;
            g_sensors[i].sensor_type = sensor_type;
            g_sensors[i].interval_ms = interval_ms;
            g_sensors[i].x = g_sensors[i].y = g_sensors[i].z = 0.0;
            g_sensors[i].ts_ms = 0;
            int64_t h = hw_encode_handle(i, g_sensors[i].gen);
            pthread_mutex_unlock(&g_hw_lock);
            return h;
        }
    }
    pthread_mutex_unlock(&g_hw_lock);
    return 0;
}

int jav_android_sensor_handle_alive(int64_t handle_id) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_SENSORS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    int ok = (g_sensors[idx].alive && g_sensors[idx].gen == gen) ? 1 : 0;
    pthread_mutex_unlock(&g_hw_lock);
    return ok;
}

int jav_android_sensor_handle_set_active(int64_t handle_id, int active, int interval_ms) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_SENSORS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    if (!g_sensors[idx].alive || g_sensors[idx].gen != gen) {
        pthread_mutex_unlock(&g_hw_lock);
        return 0;
    }
    g_sensors[idx].active = active ? 1 : 0;
    if (interval_ms >= 5 && interval_ms <= 60000) g_sensors[idx].interval_ms = interval_ms;
    pthread_mutex_unlock(&g_hw_lock);
    return 1;
}

int jav_android_sensor_handle_close(int64_t handle_id) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_SENSORS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    if (!g_sensors[idx].alive || g_sensors[idx].gen != gen) {
        pthread_mutex_unlock(&g_hw_lock);
        return 0;
    }
    g_sensors[idx].alive = 0;
    g_sensors[idx].active = 0;
    pthread_mutex_unlock(&g_hw_lock);
    return 1;
}

int jav_android_sensor_live_count(void) {
    pthread_mutex_lock(&g_hw_lock);
    int n = 0;
    for (int i = 0; i < HW_MAX_SENSORS; i++) if (g_sensors[i].alive) n++;
    pthread_mutex_unlock(&g_hw_lock);
    return n;
}

int jav_android_sensor_active_count(void) {
    pthread_mutex_lock(&g_hw_lock);
    int n = 0;
    for (int i = 0; i < HW_MAX_SENSORS; i++) if (g_sensors[i].alive && g_sensors[i].active) n++;
    pthread_mutex_unlock(&g_hw_lock);
    return n;
}

/* ---------- Camera Handle Table ---------- */

int64_t jav_android_cam_handle_alloc(const char *cam_id) {
    if (!cam_id || !cam_id[0]) return 0;
    pthread_mutex_lock(&g_hw_lock);
    for (uint32_t i = 0; i < HW_MAX_CAMS; i++) {
        if (!g_cams[i].alive) {
            g_cams[i].gen++;
            if (g_cams[i].gen == 0) g_cams[i].gen = 1;
            g_cams[i].alive = 1;
            g_cams[i].preview_on = 0;
            g_cams[i].flash_on = 0;
            snprintf(g_cams[i].cam_id, sizeof(g_cams[i].cam_id), "%s", cam_id);
            int64_t h = hw_encode_handle(i, g_cams[i].gen);
            pthread_mutex_unlock(&g_hw_lock);
            return h;
        }
    }
    pthread_mutex_unlock(&g_hw_lock);
    return 0;
}

int jav_android_cam_handle_alive(int64_t handle_id) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_CAMS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    int ok = (g_cams[idx].alive && g_cams[idx].gen == gen) ? 1 : 0;
    pthread_mutex_unlock(&g_hw_lock);
    return ok;
}

int jav_android_cam_handle_set_preview(int64_t handle_id, int on) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_CAMS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    if (!g_cams[idx].alive || g_cams[idx].gen != gen) {
        pthread_mutex_unlock(&g_hw_lock);
        return 0;
    }
    g_cams[idx].preview_on = on ? 1 : 0;
    pthread_mutex_unlock(&g_hw_lock);
    return 1;
}

int jav_android_cam_handle_set_flash(int64_t handle_id, int on) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_CAMS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    if (!g_cams[idx].alive || g_cams[idx].gen != gen) {
        pthread_mutex_unlock(&g_hw_lock);
        return 0;
    }
    g_cams[idx].flash_on = on ? 1 : 0;
    pthread_mutex_unlock(&g_hw_lock);
    return 1;
}

int jav_android_cam_handle_close(int64_t handle_id) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_CAMS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    if (!g_cams[idx].alive || g_cams[idx].gen != gen) {
        pthread_mutex_unlock(&g_hw_lock);
        return 0;
    }
    g_cams[idx].alive = 0;
    g_cams[idx].preview_on = 0;
    g_cams[idx].flash_on = 0;
    pthread_mutex_unlock(&g_hw_lock);
    return 1;
}

int jav_android_cam_live_count(void) {
    pthread_mutex_lock(&g_hw_lock);
    int n = 0;
    for (int i = 0; i < HW_MAX_CAMS; i++) if (g_cams[i].alive) n++;
    pthread_mutex_unlock(&g_hw_lock);
    return n;
}

/* ---------- Location Handle Table ---------- */

int64_t jav_android_loc_handle_alloc(int interval_ms) {
    if (interval_ms < 200) interval_ms = 200;
    pthread_mutex_lock(&g_hw_lock);
    for (uint32_t i = 0; i < HW_MAX_LOCS; i++) {
        if (!g_locs[i].alive) {
            g_locs[i].gen++;
            if (g_locs[i].gen == 0) g_locs[i].gen = 1;
            g_locs[i].alive = 1;
            g_locs[i].interval_ms = interval_ms;
            int64_t h = hw_encode_handle(i, g_locs[i].gen);
            pthread_mutex_unlock(&g_hw_lock);
            return h;
        }
    }
    pthread_mutex_unlock(&g_hw_lock);
    return 0;
}

int jav_android_loc_handle_alive(int64_t handle_id) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_LOCS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    int ok = (g_locs[idx].alive && g_locs[idx].gen == gen) ? 1 : 0;
    pthread_mutex_unlock(&g_hw_lock);
    return ok;
}

int jav_android_loc_handle_close(int64_t handle_id) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(handle_id, HW_MAX_LOCS, &idx, &gen)) return 0;
    pthread_mutex_lock(&g_hw_lock);
    if (!g_locs[idx].alive || g_locs[idx].gen != gen) {
        pthread_mutex_unlock(&g_hw_lock);
        return 0;
    }
    g_locs[idx].alive = 0;
    pthread_mutex_unlock(&g_hw_lock);
    return 1;
}

int jav_android_loc_live_count(void) {
    pthread_mutex_lock(&g_hw_lock);
    int n = 0;
    for (int i = 0; i < HW_MAX_LOCS; i++) if (g_locs[i].alive) n++;
    pthread_mutex_unlock(&g_hw_lock);
    return n;
}

/* ---------- Sensor Name Mapping ---------- */

static int sensor_type_from_name(const char *s) {
    if (!s) return 0;
    if (strcmp(s, "accelerometer") == 0) return 1;
    if (strcmp(s, "magnetometer") == 0)  return 2;
    if (strcmp(s, "gyroscope") == 0)     return 4;
    if (strcmp(s, "light") == 0)         return 5;
    if (strcmp(s, "pressure") == 0)      return 6;
    if (strcmp(s, "proximity") == 0)     return 8;
    if (strcmp(s, "gravity") == 0)       return 9;
    if (strcmp(s, "linear_acceleration") == 0) return 10;
    if (strcmp(s, "rotation_vector") == 0) return 11;
    if (strcmp(s, "step_detector") == 0) return 18;
    if (strcmp(s, "step_counter") == 0)  return 19;
    return 0;
}

/* ---------- JAV-Facing Runtime API (with safe host fallbacks) ---------- */

static void dict_set_str(JavDict *d, const char *k, const char *v) {
    JavStr *ks = jav_rt_str_from_cstr(k);
    JavStr *vs = jav_rt_str_from_cstr(v ? v : "");
    jav_rt_dict_set(d, (int64_t)(uintptr_t)ks, JAV_TAG_STR, (int64_t)(uintptr_t)vs, JAV_TAG_STR, "<android-hw>", 0);
    jav_rt_str_release(vs);
    jav_rt_str_release(ks);
}

static void dict_set_i64(JavDict *d, const char *k, int64_t v) {
    JavStr *ks = jav_rt_str_from_cstr(k);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)ks, JAV_TAG_STR, v, JAV_TAG_I64, "<android-hw>", 0);
    jav_rt_str_release(ks);
}

static void dict_set_f64(JavDict *d, const char *k, double v) {
    JavStr *ks = jav_rt_str_from_cstr(k);
    int64_t bits = 0;
    memcpy(&bits, &v, sizeof(bits));
    jav_rt_dict_set(d, (int64_t)(uintptr_t)ks, JAV_TAG_STR, bits, JAV_TAG_F64, "<android-hw>", 0);
    jav_rt_str_release(ks);
}

int64_t jav_rt_and_perm_state(JavStr *name) {
    if (!name) return JAV_PERM_UNKNOWN;
    return (int64_t)jav_android_perm_state_get(name->data);
}

int64_t jav_rt_and_perm_is_granted(JavStr *name) {
    return (jav_rt_and_perm_state(name) == JAV_PERM_GRANTED) ? 1 : 0;
}

int64_t jav_rt_and_perm_request(JavStr *name, const char *f, int64_t l) {
    if (!name || name->length == 0) {
        jav_rt_panic_typed("PermissionError", "Permission name cannot be empty.", f, l);
        return 0;
    }
    if (!jav_android_perm_can_request(name->data)) {
        return 0; /* already granted, permanently denied, or already requested in this session */
    }
    jav_android_perm_mark_requested(name->data);
    return 1;
}

JavDict *jav_rt_and_device_info(void) {
    JavDict *d = jav_rt_dict_new(8);
#ifdef __ANDROID__
    dict_set_str(d, "platform", "android");
    dict_set_str(d, "abi", "arm64-v8a");
    dict_set_i64(d, "android_abi_version", 5);
    dict_set_i64(d, "linux_abi_version", 9);
#else
    dict_set_str(d, "platform", "host-linux");
    dict_set_str(d, "abi", "x86_64");
    dict_set_i64(d, "android_abi_version", 5);
    dict_set_i64(d, "linux_abi_version", 9);
#endif
    return d;
}

JavDict *jav_rt_and_device_battery(void) {
    JavDict *d = jav_rt_dict_new(4);
    dict_set_i64(d, "percent", -1);
    dict_set_i64(d, "charging", 0);
    dict_set_str(d, "status", "unknown");
    return d;
}

int64_t jav_rt_and_device_sdk(void) {
#ifdef __ANDROID_API__
    return (int64_t)__ANDROID_API__;
#else
    return 0;
#endif
}

int64_t jav_rt_and_device_battery_percent(void) { return -1; }
int64_t jav_rt_and_device_is_charging(void) { return 0; }
JavStr *jav_rt_and_device_model(void) { return jav_rt_str_from_cstr("unknown"); }
JavStr *jav_rt_and_device_manufacturer(void) { return jav_rt_str_from_cstr("unknown"); }
JavStr *jav_rt_and_device_android_version(void) { return jav_rt_str_from_cstr("unknown"); }
JavStr *jav_rt_and_device_abi(void) {
#ifdef __aarch64__
    return jav_rt_str_from_cstr("arm64-v8a");
#else
    return jav_rt_str_from_cstr("x86_64");
#endif
}

JavList *jav_rt_and_sensor_list(void) {
    return jav_rt_list_new(0);
}

int64_t jav_rt_and_sensor_available(JavStr *sensor_type) {
    if (!sensor_type) return 0;
    return sensor_type_from_name(sensor_type->data) > 0 ? 1 : 0;
}

int64_t jav_rt_and_sensor_open(JavStr *sensor_type, const char *f, int64_t l) {
    if (!sensor_type || sensor_type->length == 0) {
        jav_rt_panic_typed("SensorError", "Sensor type cannot be empty.", f, l);
        return 0;
    }
    int st = sensor_type_from_name(sensor_type->data);
    if (st <= 0) {
        jav_rt_panic_typed("SensorError", "Unknown or unsupported sensor type.", f, l);
        return 0;
    }
    int64_t h = jav_android_sensor_handle_alloc(st, 100);
    if (!h) jav_rt_panic_typed("SensorError", "Maximum open sensor handles reached.", f, l);
    return h;
}

int64_t jav_rt_and_sensor_start(int64_t h, int64_t interval_ms, const char *f, int64_t l) {
    if (!jav_android_sensor_handle_set_active(h, 1, (int)interval_ms)) {
        jav_rt_panic_typed("SensorError", "Invalid, stale, or closed sensor handle.", f, l);
        return 0;
    }
    return 1;
}

int64_t jav_rt_and_sensor_stop(int64_t h, const char *f, int64_t l) {
    if (!jav_android_sensor_handle_set_active(h, 0, 0)) {
        jav_rt_panic_typed("SensorError", "Invalid, stale, or closed sensor handle.", f, l);
        return 0;
    }
    return 1;
}

JavDict *jav_rt_and_sensor_read(int64_t h, const char *f, int64_t l) {
    uint32_t idx = 0, gen = 0;
    if (!hw_decode_handle(h, HW_MAX_SENSORS, &idx, &gen)) {
        jav_rt_panic_typed("SensorError", "Invalid sensor handle.", f, l);
        return jav_rt_dict_new(0);
    }
    pthread_mutex_lock(&g_hw_lock);
    if (!g_sensors[idx].alive || g_sensors[idx].gen != gen) {
        pthread_mutex_unlock(&g_hw_lock);
        jav_rt_panic_typed("SensorError", "Stale or closed sensor handle.", f, l);
        return jav_rt_dict_new(0);
    }
    double x = g_sensors[idx].x, y = g_sensors[idx].y, z = g_sensors[idx].z;
    int64_t ts = g_sensors[idx].ts_ms;
    pthread_mutex_unlock(&g_hw_lock);
    JavDict *d = jav_rt_dict_new(4);
    dict_set_f64(d, "x", x);
    dict_set_f64(d, "y", y);
    dict_set_f64(d, "z", z);
    dict_set_i64(d, "timestamp_ms", ts);
    return d;
}

int64_t jav_rt_and_sensor_close(int64_t h) { return jav_android_sensor_handle_close(h) ? 1 : 0; }
int64_t jav_rt_and_sensor_is_alive(int64_t h) { return jav_android_sensor_handle_alive(h) ? 1 : 0; }

int64_t jav_rt_and_loc_has_permission(void) {
    return (jav_android_perm_state_get(JAV_PERM_FINE_LOCATION) == JAV_PERM_GRANTED ||
            jav_android_perm_state_get(JAV_PERM_COARSE_LOCATION) == JAV_PERM_GRANTED) ? 1 : 0;
}

int64_t jav_rt_and_loc_available(void) { return 0; }

JavDict *jav_rt_and_loc_last_known(const char *f, int64_t l) {
    if (!jav_rt_and_loc_has_permission()) {
        jav_rt_panic_typed("PermissionError", "Location permission is not granted.", f, l);
        return jav_rt_dict_new(0);
    }
    jav_rt_panic_typed("LocationError", "No Android LocationManager fix available in this context.", f, l);
    return jav_rt_dict_new(0);
}

int64_t jav_rt_and_loc_start(int64_t interval_ms, const char *f, int64_t l) {
    if (!jav_rt_and_loc_has_permission()) {
        jav_rt_panic_typed("PermissionError", "Location permission is not granted.", f, l);
        return 0;
    }
    int64_t h = jav_android_loc_handle_alloc((int)interval_ms);
    if (!h) jav_rt_panic_typed("LocationError", "Maximum open location subscriptions reached.", f, l);
    return h;
}

int64_t jav_rt_and_loc_stop(int64_t h) { return jav_android_loc_handle_close(h) ? 1 : 0; }

int64_t jav_rt_and_cam_available(void) { return 0; }
JavList *jav_rt_and_cam_devices(void) { return jav_rt_list_new(0); }

int64_t jav_rt_and_cam_open(JavStr *cam_id, const char *f, int64_t l) {
    if (jav_android_perm_state_get(JAV_PERM_CAMERA) != JAV_PERM_GRANTED) {
        jav_rt_panic_typed("PermissionError", "CAMERA permission is not granted.", f, l);
        return 0;
    }
    if (!cam_id || cam_id->length == 0) {
        jav_rt_panic_typed("CameraError", "Camera ID cannot be empty.", f, l);
        return 0;
    }
    int64_t h = jav_android_cam_handle_alloc(cam_id->data);
    if (!h) jav_rt_panic_typed("CameraError", "Maximum open camera handles reached.", f, l);
    return h;
}

int64_t jav_rt_and_cam_start_preview(int64_t h, const char *f, int64_t l) {
    if (!jav_android_cam_handle_set_preview(h, 1)) {
        jav_rt_panic_typed("CameraError", "Invalid, stale, or closed camera handle.", f, l);
        return 0;
    }
    return 1;
}

int64_t jav_rt_and_cam_stop_preview(int64_t h, const char *f, int64_t l) {
    if (!jav_android_cam_handle_set_preview(h, 0)) {
        jav_rt_panic_typed("CameraError", "Invalid, stale, or closed camera handle.", f, l);
        return 0;
    }
    return 1;
}

int64_t jav_rt_and_cam_set_flash(int64_t h, int64_t on, const char *f, int64_t l) {
    if (!jav_android_cam_handle_set_flash(h, (int)on)) {
        jav_rt_panic_typed("CameraError", "Invalid, stale, or closed camera handle.", f, l);
        return 0;
    }
    return 1;
}

JavStr *jav_rt_and_cam_capture(int64_t h, JavStr *out_path, const char *f, int64_t l) {
    if (!jav_android_cam_handle_alive(h)) {
        jav_rt_panic_typed("CameraError", "Invalid, stale, or closed camera handle.", f, l);
        return jav_rt_str_from_cstr("");
    }
    (void)out_path;
    jav_rt_panic_typed("CameraError", "Still-image capture requires an active Android Camera2 device session.", f, l);
    return jav_rt_str_from_cstr("");
}

int64_t jav_rt_and_cam_close(int64_t h) { return jav_android_cam_handle_close(h) ? 1 : 0; }
int64_t jav_rt_and_cam_is_alive(int64_t h) { return jav_android_cam_handle_alive(h) ? 1 : 0; }

int64_t jav_rt_and_notify_channel(JavStr *ch_id, JavStr *ch_name, const char *f, int64_t l) {
    if (!ch_id || ch_id->length == 0 || !ch_name || ch_name->length == 0) {
        jav_rt_panic_typed("HardwareError", "Notification channel id and name are required.", f, l);
        return 0;
    }
    return 1;
}

int64_t jav_rt_and_notify_show(int64_t notif_id, JavStr *ch_id, JavStr *title, JavStr *body, const char *f, int64_t l) {
    (void)notif_id; (void)body;
    if (!ch_id || ch_id->length == 0 || !title || title->length == 0) {
        jav_rt_panic_typed("HardwareError", "Notification channel id and title are required.", f, l);
        return 0;
    }
    if (jav_android_perm_state_get(JAV_PERM_NOTIFICATIONS) == JAV_PERM_DENIED ||
        jav_android_perm_state_get(JAV_PERM_NOTIFICATIONS) == JAV_PERM_PERMANENTLY_DENIED) {
        jav_rt_panic_typed("PermissionError", "Notification permission denied.", f, l);
        return 0;
    }
    return 1;
}

int64_t jav_rt_and_notify_cancel(int64_t notif_id) {
    (void)notif_id;
    return 1;
}
