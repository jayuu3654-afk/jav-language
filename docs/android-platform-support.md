# Android Platform Support Matrix — JAV v1.5.0

| ABI | Status | Notes |
|---|---|---|
| `arm64-v8a` | **Primary target** | ARM64 codegen ready; APK shell built & verified; `.so` requires NDK |
| `armeabi-v7a` | Unsupported | Not implemented |
| `x86_64` (Android) | Unsupported | Not implemented |
| `x86` | Unsupported | Not implemented |

Tested SDK levels on host: `android-36`, `android-37.0` (build-tools `36.0.0`, `36.1.0`, `37.0.0`). Connected test device detected via ADB: `CPH2617` (Android 15 / API 35, `arm64-v8a`).
