# JAV v1.5.0 Android Architecture

Independent of the Linux Qt 6.8.2 desktop backend (`jav_gui.h`). Linux **ABI v9** remains unchanged.

```text
JAV Source (src/main.jav)
  -> JAV Compiler / IR (ARM64 AAPCS64 codegen)
  -> [NDK Required] libjav_app.so (arm64-v8a)
  -> JNI Bridge (jav_android.h / jav_android_jni.c)
  -> JavBootstrapActivity.java (minimal native Android Activity, zero WebView)
  -> Android Platform APIs (aapt2 -> javac -> d8 -> zipalign -> apksigner)
  -> Signed Android APK
```

## Honest Status (NDK `25.2.9519653` Detected on Host)
- **Implemented & Verified**: Toolchain detection (`info`/`check`/`doctor`), manifest validation/generation, project scaffolding (`jav init --platform android`), direct APK build & signing (`aapt2`/`javac`/`d8`/`zipalign`/`apksigner`), **NDK `arm64-v8a` `libjav_app.so` cross-compilation (`jav_android_jni.c`)**, APK inspection, ADB device/install/launch/logcat helpers, host-testable C lifecycle/widget registry (`jav_android_jni.c`, ASan/LSan-verified), ARM64 assembly code generation.
- **Deferred**: Compiling full `src/main.jav` user logic + Bionic OpenSSL/SQLite into `libjav_app.so`, live device UI execution, camera/sensors/WorkManager, AAB bundling, Play Store release workflow.
