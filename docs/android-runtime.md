# Android Runtime — JAV v1.5.0

- Separate header/source: `native/runtime/include/jav_android.h` + `native/runtime/src/jav_android_jni.c`.
- `JAV_ANDROID_ABI_VERSION = 1`. Linux `JAV_RT_ABI_VERSION` remains `9` (zero breaking changes).
- Thread-safe mutex-protected lifecycle state machine and widget handle registry (prevents duplicate init and double-destroy; verified under ASan/LSan on Linux host).
