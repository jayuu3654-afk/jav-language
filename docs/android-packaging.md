# Android Packaging (APK / AAB) — JAV v1.5.0

- **Debug APK**: **Supported & Verified** via `jav android build <dir>` (`aapt2` → `javac` → `d8` → `zipalign` → `apksigner` + `apksigner verify`).
- **Release APK**: Requires explicit `--keystore`, `--key-alias`, and `JAV_ANDROID_KEYSTORE_PASS` env var. Never falls back to debug signing; never commits private keys.
- **Native `libjav_app.so` (`arm64-v8a`)**: Cross-compiled directly via NDK `aarch64-linux-android*-clang` when Android NDK is installed (verified with NDK `25.2.9519653` → `lib/arm64-v8a/libjav_app.so` inside the signed APK). Honestly reports `native_so_bundled: false` when NDK is absent.
- **AAB / Play Store**: **Not supported in v1.5.0** (`aab_supported: false`, `play_store_ready: false`).
