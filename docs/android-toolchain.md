# Android Toolchain Detection — JAV v1.5.0

Commands: `jav android info`, `jav android check`, `jav android doctor`.

Respects `ANDROID_HOME`, `ANDROID_SDK_ROOT`, `ANDROID_NDK_HOME`, `ANDROID_NDK_ROOT`, and `JAVA_HOME`. Never auto-downloads large SDK/NDK components.

## Verified Host Environment
- OpenJDK `21.0.13.1` (`JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64`)
- Gradle `9.9.4`
- Android SDK (`/home/jayu/Android/Sdk`): platforms `android-34`, `android-36`, `android-37.0`; build-tools `34.0.0`, `36.0.0`, `36.1.0`, `37.0.0` (`aapt2`, `d8`, `zipalign`, `apksigner`)
- **Android NDK `25.2.9519653`**: installed (`aarch64-linux-android33-clang`) — compiles real `arm64-v8a` `libjav_app.so`!
- `adb` (detects connected devices dynamically via `adb devices`)
- Emulator: absent on host (use physical USB device for runtime install/launch tests)
