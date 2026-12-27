# Android JNI Bridge — JAV v1.5.0

Under `#ifdef __ANDROID__`, `jav_android_jni.c` implements:
- `JNI_OnLoad` / `JNI_OnUnload` managing `JavaVM*`
- Global reference management for the active `Activity` (`NewGlobalRef` / `DeleteGlobalRef` — never stores invalid local JNI references)
- Lifecycle entrypoints called by `JavBootstrapActivity.java`
- `javRunOnUiThread(long callbackId)` ensuring UI updates always run on Android's main UI thread.

Status: Source implemented; ARM64 NDK compilation awaits Android NDK installation.
