# Android Debugging — JAV v1.5.0

- `jav android devices` — lists connected ADB devices (model, API level, CPU ABI)
- `jav android install <dir>` — installs APK via `adb install -r`
- `jav android run <dir>` — launches `JavBootstrapActivity` via `adb shell am start`
- `jav android logs [--lines N] [--device SERIAL]` — reads `adb logcat -d`
- `jav android inspect <app.apk>` — inspects manifest, `classes.dex`, native ABIs & signature
- Source-level native crash symbolication awaits NDK build + `.sym` generation.
