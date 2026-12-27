# JAV v1.7.0 — Native Android UI, Closures, Lifecycle & Multi-Module

## Verified on Hardware (`OPPO CPH2617`, Android 15 / API 35, `arm64-v8a`)

- **Android Runtime ABI**: bumped to `v3` (`JAV_ANDROID_ABI_VERSION = 3`). Linux ABI stays `v9`.
- **Real Native Android Views (`android_ui`)**: `text`, `button`, `input`, `multiline`, `checkbox`, `switch`, `radio`, `image`, `scroll`, `spacer`, `panel`, `vertical`/`column`, `horizontal`/`row`, `add`, `remove`, `set_content`, `set_text`, `get_text`, `set_visible`, `set_enabled`, `set_padding`, `set_size`, `set_style`, `destroy`, `is_alive`. Zero WebView, zero Python, zero Java business logic.
- **Generation-Tagged Opaque Handles**: 64-bit `(gen << 32) | (slot + 1)` handles reject stale, destroyed, and invalid handles cleanly; destroyed slots increment generation on reuse.
- **Closure & Callback Bridge**: `android_ui.on_click(btn, fn)`, `android_ui.remove_click(btn)`, and `android_ui.dispatch(fn)` retain/release `JavClosure*` safely **outside** `g_and_lock` to prevent deadlocks. Exceptions inside callbacks are caught and logged to Android Logcat (`JAV` tag).
- **UI-Thread Confinement**: Mutating Android views from background OS threads triggers `AndroidUIThreadError`. Use `android_ui.dispatch(fn)` to marshal work onto the Android UI thread via a thread-safe FIFO queue (`postUiDispatch` -> `runOnUiThread`).
- **Activity Lifecycle Callbacks (`android`)**: `on_create`, `on_start`, `on_resume`, `on_pause`, `on_stop`, `on_destroy`, `on_lifecycle`, `lifecycle_state`, `is_ui_thread`.
- **Multi-Module Android Compilation**: `android/builder.py` now uses `native.modules.load_module_graph` + `native.lowering.lower_module_graph` with IR verification, optimization, ARC insertion, and ownership verification. Circular imports fail cleanly.
- **ARM64 PIC Fixes**: `native/backend/arm64_aapcs64.py` now emits `:got:` / `:got_lo12:` loads for `CLOSURE_NEW`, `GLOBAL_GET`, and `GLOBAL_SET` so NDK `ld.lld -shared -fPIC` links closures and cross-module globals cleanly.
- **CLI**: Added `jav android init <dir> [--name N] [--package P] [--force]`.

## Concurrency & Lifetime Boundaries

- **UI Thread vs POSIX pthreads vs Cooperative Async**: Android Views are strictly confined to the UI thread (`AndroidUIThreadError` on off-thread mutation). `android_ui.dispatch()` safely posts work back to the UI thread.
- **Closures & JNI References**: `JavClosure*` callbacks are ARC-retained when registered and ARC-released on replacement, removal, widget destruction, or `jav_android_shutdown()`. `g_activity_global` and `g_activity_cls_global` are released in `onDestroy` / `JNI_OnUnload`.

## Still Deferred (Not in v1.7.0)

- Android OpenSSL / HTTP / TLS / WebSocket
- Android SQLite
- `shm_open` IPC on Bionic
- `armeabi-v7a`, Android `x86_64`, AAB, Play Store publishing, camera/sensors, WorkManager
