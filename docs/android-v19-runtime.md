# JAV v1.9.0 — Android Hardware APIs & Device Services (Android ABI v5)

## Overview

JAV v1.9.0 adds a modular, permission-gated C11 hardware abstraction layer (`native/runtime/include/jav_android_hw.h`, `native/runtime/src/jav_android_hw.c`) integrated with Activity lifecycle management (`onPause` deactivates sensors & camera preview; `onStop`/`onDestroy` closes all open camera, sensor, and location handles).

- **Android ABI**: `5` (`JAV_ANDROID_ABI_VERSION = 5`)
- **Linux ABI**: `9` (unchanged)
- **Target**: `arm64-v8a` (API 24+ compatible)

## Registered Modules (`native/stdlib/module_registry.py`)

- `android_permissions`: `state(name)`, `is_granted(name)`, `request(name)` (with request-once guard to prevent dialog spam)
- `android_device`: `info()`, `battery()`, `sdk()`, `battery_percent()`, `is_charging()`, `model()`, `manufacturer()`, `android_version()`, `abi()`
- `android_sensors`: `list()`, `available(type)`, `open(type)`, `start(h, interval_ms)`, `stop(h)`, `read(h)`, `close(h)`, `is_alive(h)`
- `android_location`: `has_permission()`, `available()`, `last_known()`, `start(interval_ms)`, `stop(h)`
- `android_camera`: `available()`, `devices()`, `open(id)`, `start_preview(h)`, `stop_preview(h)`, `set_flash(h, on)`, `capture(h, out_path)`, `close(h)`, `is_alive(h)`
- `android_notify`: `channel(id, name)`, `show(id, ch_id, title, body)`, `cancel(id)`

## Honest Verification Status

- **C Runtime & Handle Safety**: Implemented and verified under host ASan (`tests/test_v19_android_hardware.py`).
- **Android ARM64 Build**: Compiled into `lib/arm64-v8a/libjav_app.so` via NDK `aarch64-linux-android24-clang -shared -fPIC -Wl,--no-undefined` and packaged into a signed APK.
- **Physical-Device JNI Calls (Camera2 / SensorManager / LocationManager / BatteryManager / NotificationManager)**: **Not yet wired to live Java framework objects and NOT device-tested** (`adb devices` was empty during this session). The C runtime layer safely returns `PermissionError`, `CameraError`, `LocationError`, or default metadata rather than crashing or faking hardware results.
