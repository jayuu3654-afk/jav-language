# Android Application Lifecycle — JAV v1.5.0

Strict states (`jav_android.h`): `NONE → CREATED → STARTED → RESUMED → PAUSED → STOPPED → RESTART → DESTROYED`.
Duplicate `jav_android_init()` calls return `0` safely without resetting active state.
Note: Android may terminate a stopped process without invoking `onDestroy()`; persist important state in `onPause()`/`onStop()`.
