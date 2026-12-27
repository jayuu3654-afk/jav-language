# Android Build Pipeline — JAV v1.5.0

Direct host SDK build (zero Gradle network downloads required):
1. `aapt2 compile` (`android/res/`) → `res.zip`
2. `aapt2 link` (`AndroidManifest.xml` + `android.jar`) → `unsigned.apk`
3. `javac --release 11` (`JavBootstrapActivity.java`) → `.class`
4. `d8` → `classes.dex`
5. Inject `classes.dex` (and `lib/arm64-v8a/libjav_app.so` when NDK is installed)
6. `zipalign -f 4` → `aligned.apk`
7. `apksigner sign` + `apksigner verify`

Release builds (`--release`) strictly require `--keystore`, `--key-alias`, and `JAV_ANDROID_KEYSTORE_PASS` — never falling back to debug signing.
