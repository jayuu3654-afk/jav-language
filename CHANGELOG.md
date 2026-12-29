# Changelog

All notable changes to the JAV programming language are documented here.

## [2.3.0] - 2026-12-29

**Freestanding Trial-Deletion Cycle Collector & Cyclic List Graphs (`native-core`, Zero GCC/as/ld/libc, Linux ABI v9, Android ABI v5).**

### Added
- **Freestanding Bacon-Rajan / Trial-Deletion Cycle Collector (`native/runtime_core/jav_core_x86_64.s`)**:
  - Tracks all live `JavList` objects in an intrusive doubly-linked list (`jav_core_gc_head`) using existing ABI v9 `JavGCHeader.gc_prev` / `gc_next` fields (zero ABI change, zero extra per-object allocations).
  - Iterative $O(1)$-stack fixed-point reachability propagation (states `1=LIVE`, `2=DYING`, `3=FRONTIER`, `4=REACHABLE`, `5=UNREACHABLE`).
  - Safe two-pass reclamation: severs unreachable edges, decrements survivor refcounts when an unreachable cycle pointed to a reachable list, releases non-list children (`JavStr`), then unlinks and frees `items` + `JavList` via `jav_core_free`.
  - Public API: `jav_core_gc_collect`, `jav_core_gc_stats`, `jav_core_gc_enable`, `jav_core_gc_disable`, `jav_core_gc_set_threshold`, `jav_core_root_register`, `jav_core_root_unregister`.
  - Real `CLOCK_MONOTONIC` duration measurement (`SYS_clock_gettime = 228`).
  - Auto-collects after `64` non-zero releases (configurable) and on `jav_rt_shutdown()`.
- **Cyclic List Support & Cycle-Aware Display**:
  - Removed cycle rejection from `jav_rt_list_append` and `jav_rt_list_set`; direct self-cycles, 2/3/10-node cycles, and mixed reachable/unreachable graphs are now supported and collected.
  - Added 64-entry `jav_core_show_stack` to print `[...]` on cyclic lists (exact 4-way parity with Interpreter, VM, and compatibility native runtime).
- **CLI (`jav.py`)**: Added `jav runtime gc`, `jav runtime gc stats`, `jav runtime gc collect`, and `jav help gc`.
- **Tests & Docs**: `tests/test_v23_cycle_gc.py`, `tests/test_v23_native_graphs.py`, `tests/test_v23_runtime_parity.py`, `docs/runtime-v23.md`.

### Changed
- Bumped version to **`2.3.0`** (Linux ABI remains **`9`**, Android ABI remains **`5`**).

## [2.2.1] - 2026-12-28

**Freestanding Runtime Stabilization & Memory Safety (`native-core`, Linux ABI v9, Android ABI v5).**

### Fixed & Hardened
- **Allocator & Handle Validation (`native/runtime_core/jav_core_x86_64.s`)**:
  - `jav_core_alloc`: tightened `SYS_mmap` failure check to `cmpq $-4095, %rax; jae .Lalloc_oom`.
  - `jav_core_free`: added low/null-page (`< 4096`), 16-byte alignment, bounded 64-slot freed-ring check before dereferencing header, `mapped_size` validation (`>= 4096`, page-aligned, `<= 256 MiB + 4096`), and `SYS_munmap` error check.
  - Shared `.Lchk_list_handle` validator applied across `retain`, `release`, `append`, `get`, `set`, `pop`, and `clear`.
  - Capacity overflow guards (`<= 16,777,216` elements) in `jav_rt_list_new` and `jav_rt_list_append`.
  - Refcount overflow guard in `jav_rt_list_retain`.
  - Popped and cleared list slots are zeroed to avoid stale pointers in unused backing storage.
- **Bounded Indirect Cycle Rejection & Show Depth Limit**:
  - Added `.Llist_contains` (bounded DFS, max depth `64`) in `jav_rt_list_append` and `jav_rt_list_set` so direct and indirect cycles (`A -> B -> A`, `A -> B -> C -> A`) are rejected immediately with exit code `1` while non-cyclic DAGs remain supported.
  - Added `jav_core_show_depth` recursion guard (max depth `64`) in `jav_rt_show_item`.
- **CLI Help (`jav.py`)**: Added `jav help runtime`, updated `jav help memory` (ABI v9) and `jav help build` (`--runtime-profile`, `--toolchain`), and used `v{__version__}` in `cmd_runtime`.

### Added
- **Stabilization & Stress Tests (`tests/test_v221_stabilization.py`)**: Indirect cycle rejection (2-node append/set, 3-node), shared DAG parity, allocator/handle guards (direct `jav_core_free` double-free, misaligned free, low handle, zero/huge alloc, capacity overflow, empty pop), 1,000-cycle + 500-nested-shared stress test (7,000 exact allocations, 0 leaks), CLI help/error tests, and ELF64 header verification.

### Changed
- Bumped version to **`2.2.1`** (Linux ABI remains **`9`**, Android ABI remains **`5`**).
- Updated `docs/runtime-v22.md` with exact allocator, freed-ring reuse, indirect-cycle depth, and single-threaded limitations.

## [2.2.0] - 2026-12-27

**Freestanding Managed Memory & Native Lists (`native-core`, Zero GCC/as/ld/libc, Linux ABI v9, Android ABI v5).**

### Added
- **Managed `mmap`/`munmap` Allocator (`native/runtime_core/jav_core_x86_64.s`)**: 16-byte header (`JAVMEM22` magic + mapped size), 256 MiB overflow check, double-free & invalid-handle detection, and `.bss` tracking globals (`jav_core_alloc_count`, `jav_core_free_count`, `jav_core_live_objects`, `jav_core_live_bytes`, `jav_core_peak_bytes`).
- **Native `JavList` (ABI v9 Layout)**: `new`, `retain`, `release` (with `gc_state=2` dying guard), `append` (2x dynamic growth + self-cycle rejection), `get`/`set` (positive/negative indexing + bounds check + cycle guard), `pop` (empty-list guard), `len`, `clear`, and recursive `show`.
- **Assembler Additions (`native/toolchain/x86_assembler.py`)**: Added `shlq $imm, %reg` and `movq $imm32, mem`.
- **Runtime CLI (`jav.py`)**: Added `jav runtime info | check | doctor | memory | verify`.
- **Tests & Docs**: `tests/test_v22_native_lists.py` (4-way Interpreter/VM/Compatibility/native-core parity, OOB, cycle rejection, 20-cycle zero-leak stress test, double-free guard, CLI), `docs/runtime-v22.md`.

### Changed
- Bumped version to **`2.2.0`** (Linux ABI remains **`9`**, Android ABI remains **`5`**).

## [2.1.0] - 2026-12-27

**Freestanding Linux x86-64 Core Runtime — Zero GCC, Zero GNU `as`/`ld`, Zero `libc` (Linux ABI v9; Android ABI v5 unchanged).**

### Added
- **Freestanding Core Runtime (`native/runtime_core/jav_core_x86_64.s`, `__init__.py`)**: Assembled, archived (`libjav_core.a`), and statically linked solely by JAV's own toolchain. Implements `_start` → `main` → Linux `exit(rc)`, `mmap`/`munmap` syscalls, `write(1, ...)` stdout output for `none`/`bool`/`i64`/`JavStr*` (ABI v9 layout), and `JavStr` ARC retain/release.
- **Runtime Profiles (`native/executable.py`, `jav.py`)**: Added `--runtime-profile compatibility|native-core|extended` with honest build metadata (`runtime_profile`, `runtime_abi`, `runtime_implementation`, `uses_libc`, `uses_gcc`, `uses_gnu_as`, `uses_gnu_ld`, `freestanding`, `toolchain_independent`, `external_dependencies`).
- **Assembler Addition (`native/toolchain/x86_assembler.py`)**: Added `movb %r8, mem` for integer-to-ASCII stack formatting.
- **Tests & Docs**: `tests/test_v21_native_core.py` (verifies 8 KB freestanding binary runs directly on Linux with `ldd: not a dynamic executable` and exact metadata), `docs/runtime-v21.md`.

### Changed
- Bumped version to **`2.1.0`** (Linux ABI remains **`9`**, Android ABI remains **`5`**).

## [2.0.0] - 2026-12-27

**Custom x86-64 Assembler, ELF64 Object Writer, Static Archive Writer & Independent Static ELF64 Linker (Linux ABI v9; Android ABI v5 unchanged).**

### Added
- **Custom x86-64 Assembler (`native/toolchain/x86_assembler.py`)**: Two-pass AT&T x86-64 assembler encoding the `X86_64SysVBackend` instruction subset (GP ALU, REX/ModRM/SIB, RIP-relative addressing, SSE2 scalar doubles, `setCC`/`jCC`, `call`/`jmp`/`ret`/`syscall`, local branch resolution, and relocation fixups).
- **ELF64 Relocatable Object Writer & Reader (`native/toolchain/elf_writer.py`)**: Emits valid `ET_REL` `EM_X86_64` `.o` files (independently verified with GNU `readelf` and `objdump`).
- **Static Archive Writer & Reader (`native/toolchain/archive.py`)**: Genuine `!<arch>\n` `.a` format with long filename table (`//`), independently verified with GNU `ar t`.
- **Static ELF64 Linker (`native/toolchain/elf_linker.py`)**: Links `ET_REL` objects and `.a` archive members into runnable Linux `x86-64` `ET_EXEC` `PT_LOAD` executables with zero GNU `ld`/GCC calls; detects duplicate symbols, undefined symbols, missing entry points, and relocation overflows.
- **Orchestration & CLI (`native/executable.py`, `jav.py`)**: Added `--toolchain jav|system` to `jav build`, plus `jav assemble`, `jav link`, and `jav toolchain info|check|doctor|verify`. Build metadata honestly records `assembler`, `object_writer`, `archive_writer`, `linker`, `runtime_compiler`, `external_tools_used`, and `toolchain_independent: false` (runtime C compilation and dynamic libc linking remain transitional).
- **Tests & Docs**: `tests/test_v20_toolchain.py`, `docs/toolchain-v20.md`.

### Changed
- Bumped version to **`2.0.0`** (Linux ABI remains **`9`**, Android ABI remains **`5`**).

## [1.9.0] - 2026-12-27

**Android Hardware Abstraction Layer, Permissions, Generation-Tagged Handles & Lifecycle Cleanup (Android ABI v5; Linux ABI remains v9).**

### Added
- **Hardware C ABI & Implementation (`native/runtime/include/jav_android_hw.h`, `native/runtime/src/jav_android_hw.c`)**: Generation-tagged 64-bit opaque handles for cameras, sensors, and location subscriptions with stale-handle & double-close protection, permission state machine with request-once guard, and lifecycle hooks (`onPause` deactivates active sensors/preview; `onStop`/`onDestroy` closes all hardware handles).
- **Registered Stdlib Modules (`native/stdlib/module_registry.py`)**: `android_permissions`, `android_device`, `android_sensors`, `android_location`, `android_camera`, `android_notify`.
- **Android Builder & CLI (`android/builder.py`, `jav.py`)**: Compiles `jav_android_hw.c` into `arm64-v8a` `libjav_app.so`; added `jav android camera check`, `jav android sensors list`, and `jav android location check`.
- **Tests, Docs & Example**: `tests/test_v19_android_hardware.py` (ASan harness + CLI + ARM64 APK build), `docs/android-v19-runtime.md`, `examples/android/v19_hardware/src/main.jav`.

### Changed
- Bumped version to **`1.9.0`** and `JAV_ANDROID_ABI_VERSION` to **`5`** (Linux `JAV_RT_ABI_VERSION` remains **`9`**).

### Honest Scope Note
- Live Java-side Camera2 / SensorManager / LocationManager / BatteryManager / NotificationManager bindings are not yet device-tested (`adb devices` was empty); the C ABI safely raises `PermissionError` / `CameraError` / `LocationError` instead of faking hardware data.

## [1.8.0] - 2026-12-27

**Android Native Runtime Parity — Direct `jav_net.c`, `jav_net_v13.c` & `jav_db_ipc.c` Compilation, Pure-C WebSocket SHA-1/Base64, Android Shared Memory & Optional OpenSSL/SQLite Hooks (Android ABI v4; Linux ABI remains v9).**

### Added
- **Direct Android Bionic Networking, HTTP/1.1, WebSocket & IPC (`android/builder.py`, `jav_net.c`, `jav_net_v13.c`, `jav_db_ipc.c`)**: Replaced `jav_android_stubs.c` in the Android build pipeline with real compiled `jav_net.c`, `jav_net_v13.c`, and `jav_db_ipc.c`. Linked cleanly with NDK `aarch64-linux-android24-clang -shared -fPIC -Wl,--no-undefined` against Bionic (`libm.so`, `liblog.so`, `libdl.so`, `libc.so` — zero glibc, zero stubs).
- **Pure-C RFC 3174 SHA-1, Base64 & `/dev/urandom` Entropy (`jav_net_v13.c`)**: When `JAV_HAS_OPENSSL=0` (Android default unless OpenSSL is bundled), RFC 6455 `ws://` WebSocket works natively without OpenSSL. `net.tls_connect` and `https://` cleanly raise `TLSError` when OpenSSL is absent.
- **Android Shared Memory (`jav_db_ipc.c`)**: Uses `ASharedMemory_create` via `dlopen("libandroid.so")` on API 26+, falling back to bounded file-backed `mmap` on API 24–25 (since POSIX `shm_open` is absent in Bionic).
- **Opt-In External Cross-Build Hooks (`android/builder.py`)**: `JAV_ANDROID_OPENSSL_DIR` (`-DJAV_HAS_OPENSSL=1` + bundle `libssl.so`/`libcrypto.so`) and `JAV_ANDROID_SQLITE_DIR` (bundle `libsqlite3.so` loaded via `dlopen("libsqlite3.so")`). Metadata records `android_abi_version: 4`, `linux_abi_version: 9`, `openssl_bundled`, and `sqlite_bundled`.
- **Tests, Docs & Example**: `tests/test_v18_android_parity.py` (ASan no-OpenSSL TCP/pipe/`TLSError` harness + NDK `arm64-v8a` ELF64 `NEEDED` audit), `docs/v18-android-runtime.md`, `examples/android/v18/runtime_parity.jav`.

### Changed
- Bumped version to **`1.8.0`** and `JAV_ANDROID_ABI_VERSION` to **`4`** (Linux `JAV_RT_ABI_VERSION` remains **`9`**).

## [1.7.0] - 2026-12-27

**Native Android UI Framework, Safe JAV Closure Callbacks, Activity Lifecycle & Multi-Module Compilation (Android ABI v3; Linux ABI remains v9).**

### Added
- **Native Android UI Module (`android_ui`, `native/stdlib/module_registry.py`, `android/project.py`)**: Real native Android Views (`TextView`, `Button`, `EditText`, multiline, `CheckBox`, `RadioButton`, `Switch`, `ImageView`, `ScrollView`, `LinearLayout`, spacer, panel) via JNI bridge (`createView`, `addViewToParent`, `removeViewFromParent`, `setRootView`, `setViewText`, `getViewText`, `setViewVisible`, `setViewEnabled`, `setViewPadding`, `setViewSize`, `setViewStyle`, `destroyView`, `postUiDispatch`). Zero WebView, zero Python, zero Java business logic.
- **Generation-Tagged Handle Registry & Closure Callbacks (`native/runtime/include/jav_android.h`, `native/runtime/src/jav_android_jni.c`)**: 64-bit `(gen << 32) | (slot + 1)` handles reject stale/destroyed/invalid IDs; `JavClosure*` callbacks are retained/released safely **outside** `g_and_lock`; exceptions inside callbacks are caught and logged.
- **UI-Thread Confinement & Dispatch Queue**: Off-thread UI mutation raises `AndroidUIThreadError`. `android_ui.dispatch(fn)` enqueues closures onto a thread-safe FIFO queue executed via `runOnUiThread(() -> javRunDispatch())`.
- **Activity Lifecycle Callbacks (`android`)**: Registered `on_create`, `on_start`, `on_resume`, `on_pause`, `on_stop`, `on_destroy`, `on_lifecycle`, `lifecycle_state`, `is_ui_thread`.
- **Multi-Module Android Compilation (`android/builder.py`)**: Uses `native.modules.load_module_graph` + `native.lowering.lower_module_graph` + IR verify/optimize/ARC/ownership verify; records compiled module names in `.javandroid.json` metadata. Circular imports fail cleanly.
- **CLI**: Added `jav android init <dir> [--name N] [--package P] [--force]`.
- **Docs & Examples**: `docs/android-v17-ui.md`, `examples/android/v17_multimodule_ui/`, `tests/test_v17_android_ui.py`.
- **Live Hardware Verification (CPH2617, Android 15 / API 35, `arm64-v8a`)**: Built signed multi-module APK (102,876 bytes), installed, launched, verified `JNI_OnLoad (Android ABI v3, RegisterNatives OK)`, `V17_LIVE_UI_READY`, `rc=0`, `LIFECYCLE_ON_START`, `LIFECYCLE_ON_RESUME`, real `TextView`/`EditText`/`Button` hierarchy via `uiautomator dump`, and live closure click counter updates across modules (`Clicks: 1` -> `Clicks: 29`).

### Fixed
- **`native/backend/arm64_aapcs64.py`**: Switched `CLOSURE_NEW`, `GLOBAL_GET`, and `GLOBAL_SET` to `:got:` / `:got_lo12:` PIC relocations so NDK `ld.lld -shared -fPIC` links closures and cross-module globals without relocation errors.
- **`android/project.py`**: Added `root.setFitsSystemWindows(true)` in `setRootView` for cleaner Android 15 action-bar spacing.

### Changed
- Bumped version to **`1.7.0`** and `JAV_ANDROID_ABI_VERSION` to **`3`** (Linux `JAV_RT_ABI_VERSION` remains **`9`**).

## [1.6.0] - 2026-12-27

**Real Native Android ARM64 JAV Execution, JNI `RegisterNatives`, & Live Android 15 Verification (Android ABI v2; Linux ABI remains v9).**

### Added
- **Real User JAV -> ARM64 -> `libjav_app.so` Pipeline (`android/builder.py`)**: Compiles `src/main.jav` through JAV's lexer, parser, IR, and `Arm64AAPCS64Backend(is_library=True)`, links it with 7 core Bionic-compatible C runtime files (`jav_rt.c`, `jav_stdlib.c`, `jav_async.c`, `jav_thread.c`, `jav_sys.c`, `jav_gui.c`, `jav_android_jni.c`) + `jav_android_stubs.c` via NDK `aarch64-linux-android<min_sdk>-clang -shared -fPIC -Wl,--no-undefined` into `lib/arm64-v8a/libjav_app.so`.
- **JNI `RegisterNatives` & Logcat/UI Output (`native/runtime/src/jav_android_jni.c`, `jav_rt.c`, `android/project.py`)**: Registers 10 native methods onto `JavBootstrapActivity` in `JNI_OnLoad`, executes real compiled ARM64 `jav_fn___jav_main()` on startup, routes `show` output to Android logcat (`tag: JAV`) AND the Activity's native `TextView` via `javGetOutputLog()`, and delivers native button clicks via `javDispatchClick()` / `javGetClickCount()`.
- **Android Bionic Compatibility Shims (`native/runtime/src/jav_android_stubs.c`)**: Honest runtime errors for desktop-only OpenSSL HTTP/TLS/WS not yet cross-built for Android (zero undefined symbols, zero fake success).
- **Live Hardware Verification (CPH2617, Android 15 / API 35, `arm64-v8a`)**: Built, signed (94,684 bytes), installed, launched, and verified real `add(19, 23) = 42` and recursive `fib(10) = 55` in `adb logcat -s JAV`.

### Fixed
- **`native/backend/arm64_aapcs64.py`**: Moved `.Lstr_obj_*` descriptors from `.section .rodata` to `.section .data.rel.ro` for PIC `-shared` Android `.so` compatibility (eliminates `R_AARCH64_ABS64` linker error), added `is_library=True`, and added missing `IROp.TO_TEXT`, `IROp.TYPE_OF`, and `IROp.STR_LEN` codegen (caught live on Android 15 hardware!).

### Changed
- Bumped version to **`1.6.0`** and `JAV_ANDROID_ABI_VERSION` to **`2`** (Linux `JAV_RT_ABI_VERSION` remains **`9`**).

## [1.5.0] - 2026-12-27

**Android Application Framework, Toolchain Detection, JNI Bridge & Direct APK Pipeline (Linux ABI remains v9).**

### Added
- **Android Toolchain Detection (`android/toolchain.py`)**: Detects `ANDROID_HOME`/`ANDROID_SDK_ROOT`, `ANDROID_NDK_HOME`, `JAVA_HOME`, JDK, Gradle, build-tools (`aapt2`, `d8`, `zipalign`, `apksigner`), platforms (`android.jar`), `adb`, `emulator`, and live connected devices — zero auto-downloads.
- **Manifest Generator & Scaffolding (`android/manifest.py`, `android/project.py`)**: Explicit permission declarations only (zero auto-requested permissions), reverse-domain package ID validation, `jav init MyApp --platform android`, minimal `JavBootstrapActivity.java` (zero WebView, zero Python).
- **Direct APK Builder & Inspector (`android/builder.py`)**: Real `aapt2` → `javac --release 11` → `d8` → NDK `arm64-v8a` `libjav_app.so` → `zipalign` → `apksigner sign/verify` pipeline + `inspect_apk()`. Release builds strictly refuse silent debug signing; records `aab_supported: false` and `play_store_ready: false`.
- **ADB Helpers (`android/adb.py`)**: `devices`, `install`, `run`, `logs` (logcat).
- **Android C/JNI Runtime (`native/runtime/include/jav_android.h`, `native/runtime/src/jav_android_jni.c`)**: `JAV_ANDROID_ABI_VERSION = 1` with mutex-protected lifecycle state machine (`NONE..DESTROYED`), duplicate-init guard, widget handle registry (`JAV_AND_W_TEXT..BOTTOM_NAV`), and `#ifdef __ANDROID__` JNI `JavaVM` / global-ref hooks. Verified on host under ASan/LSan.
- **CLI, Examples, Docs & Tests**: Added `jav help android`, `jav android info|check|doctor|devices|logs|build|package|inspect|install|run|clean`, 12 reference examples in `examples/android/`, 18 docs (`docs/v15-android-architecture.md`, `docs/android-*.md`), and `tests/test_v15_android.py`.

### Changed
- Bumped version to **`1.5.0`** (kept Linux `JAV_RT_ABI_VERSION` at **`9`** for full backward compatibility).

## [1.4.0] - 2026-12-27

**Native Desktop GUI Framework, Qt 6.8.2 Backend & Application Packaging (`ABI v9`).**

### Added
- **Backend-Independent GUI Architecture (`native/runtime/include/jav_gui.h`, `native/runtime/src/jav_gui.c`)**: Pure C vtable (`JavGuiBackend`) isolating toolkit code; dynamically loads `libjav_gui_qt6.so` via `dlopen()` so non-GUI binaries link zero Qt libraries. Enforces UI-thread confinement (`GUIThreadError`), destroyed-handle safety, callback retention, and recursion depth limits (`16`).
- **Native Qt 6.8.2 Backend (`native/runtime/src/jav_gui_qt6.cpp` → `libjav_gui_qt6.so`)**: Zero-`moc` C++17 backend supporting X11 (`xcb`), Wayland, and headless `offscreen` (`QT_QPA_PLATFORM=offscreen`). Tracks live widgets/containers via `QObject::destroyed` to eliminate Qt parent-cascade double-deletes.
- **Window Management & 17 Native Widgets**: Multi-window creation, resize, min/max/restore/fullscreen, DPI scaling, icon, close/resize/shortcut events; `label`, `button`, `input`, `textarea`, `checkbox`, `radio`, `dropdown`, `slider`, `progress`, `image`, `scroll`, `list`, `table`, `separator`, `tabs`, `menu`, `toolbar`.
- **Layouts, 2D Canvas, Themes, Dialogs & Accessibility**: `vertical`/`horizontal`/`grid`/`fixed` layouts; `QPainter` 2D vector canvas (`line`, `rect`, `rounded_rect`, `circle`, `text`, `image`, transforms, clipping, `render_png`); `light`/`dark`/`system` themes + QSS styling; file/dir/message/confirm dialogs, clipboard, `notify-send` notifications, accessible name/description/tooltip/focus.
- **Compiler, Packaging CLI, Examples, Docs, Tests & Benchmarks**: Added `jav gui info|check|package`, `jav help gui`, 7 examples in `examples/gui/`, 11 docs (`docs/v14-architecture.md`, `docs/gui-*.md`), `tests/test_v14_gui.py`, and `benchmarks/benchmark_v14_gui.py`.

### Changed
- Bumped version to **`1.4.0`** and `JAV_RT_ABI_VERSION` / `JAV_NATIVE_ABI_VERSION` to **`9`** (adds tags `27..30`).
- Enabled method syntax on **closure-captured handles** (`self._cell_vars`) in `native/lowering/ast_lowering.py` (fixes `status.set_text(...)` inside event callbacks).
- Auto-wrapped top-level function identifiers passed to `IRType.CLOSURE` stdlib params in `__jav_clwrap_*` IR trampolines.

## [1.3.0] - 2026-12-27

**Native Networking, TLS, WebSockets, SQLite Databases, IPC & Atomics (`ABI v8`).**

### Added
- **Native Networking, TLS & Linux `epoll` Async (`native/runtime/src/jav_net_v13.c`, `import net`)**: POSIX TCP client/server, UDP, IPv4/IPv6 DNS (`getaddrinfo`), timeouts, EINTR retries, partial send/recv loops, OpenSSL 3 TLS client (`SSL_VERIFY_PEER`, SNI, hostname & custom CA verification, handshake timeout), and nonblocking `epoll`-backed async tasks (`async_connect`, `async_accept`, `async_send`, `async_receive`).
- **RFC 6455 WebSocket (`import websocket`)**: `ws://` & `wss://` client and server-side HTTP `101` upgrade using OpenSSL 3 SHA-1/Base64/RAND, text/binary/ping/pong/close frames, client masking, configurable size limits, and strict rejection of RSV bits, invalid opcodes, unmasked client frames, and oversized payloads.
- **Database Abstraction & SQLite3 (`native/runtime/src/jav_db_ipc.c`, `import database`, `import sqlite`, `import postgres`)**: Real native SQLite3 driver loaded via `dlopen("libsqlite3.so.0")` (zero `sqlite3.h` build dependency, zero Python): prepared statements, `bind_i64`/`f64`/`text`/`blob`/`null`, transactions (`begin`/`commit`/`rollback`), `busy_timeout`, `pthread_self()` owner-thread confinement, parent-connection retain on statements, and use-after-close protection. PostgreSQL (`import postgres`) provides a `libpq.so.5` probe and honest deferred error.
- **Native IPC (`import ipc`)**: Unix domain sockets (`0600` perms, auto-unlink on close), POSIX pipes (`FD_CLOEXEC`, EOF handling), and bounded POSIX shared memory (`shm_open` `0600`, `-lrt`, strict bounds checks).
- **Native Atomics & GC Deferral Pressure (`import atomic`)**: `seq_cst` Sendable `atomic.i64` (`load`, `store`, `exchange`, `compare_exchange`, `add`, `sub`) verified under **TSan (0 data races)**, plus `jav_rt_gc_deferred()` reported in `jav_rt_gc_print_stats()`.
- **CLI Help & Docs**: Added `jav help net|websocket|database|ipc|atomic` and 10 new documentation files under `docs/`.
- **Tests & Benchmarks**: Added `tests/test_v13_net_db_ipc.py` (ASan/LSan `live=0` + TSan) and `benchmarks/benchmark_v13.py`.

### Changed
- Bumped version to **`1.3.0`** and `JAV_RT_ABI_VERSION` to **`8`** (adds tags `20..26`, links `-lrt`).
- Fixed `jav_rt_task_spawn()` initial-refcount transfer in `jav_net_v13.c` async tasks via `spawn_owned_task()`, eliminating task/socket retention leaks caught by ASan/LSan.

## [1.2.0] - 2026-12-27

**Native OS Multithreading, Thread-Safe Runtime & Multi-Core Parallel Execution (`ABI v7`).**

### Added
- **POSIX `pthread` Native Threading (`native/runtime/src/jav_thread.c`)**: Real OS threads via `thread.spawn(fn[, arg])`, `thread.join(handle)`, `thread.detach(handle)`, `thread.is_alive(handle)`, `thread.current_id()`, and `thread.sleep(ms)`. Rejects self-join, double-join, join-after-detach, and invalid handles; never falls back to the main thread if `pthread_create` fails.
- **Native OS Synchronization & Sendable Channels**: Real `pthread_mutex_t` (`thread.mutex`, owner-checked unlock & recursive-lock detection), `pthread_cond_t` counting semaphore (`thread.semaphore`), and thread-safe FIFO channel (`thread.channel`) enforcing **Sendable-only** transfer (`none`, `bool`, `i64`, `f64`, `text`, thread sync handles — rejecting mutable `list`/`dict`/`closure`/`ptr`).
- **Compiler & IR Integration**: Added `THREAD_SPAWN` IR instruction + verifier/optimizer/ownership rules, `thread` module in `native/stdlib/module_registry.py` and Python Interpreter/VM (`standard_library/thread_mod.py`), method syntax (`lock.acquire()`, `ch.send()`, etc.), and `jav help thread`.
- **TSan Sanitizer Build Support**: Added `sanitize_thread=True` caching `libjav_rt_tsan.a` (`-fsanitize=thread -pthread`).
- **Tests, Benchmarks & Docs**: Added `tests/test_v12_threads.py` (ASan + LSan + TSan), `benchmarks/benchmark_v12_threads.py`, `docs/threading-architecture.md`, `docs/native-threading.md`, `docs/async-vs-threads.md`, and updated `docs/thread-safety.md`, `docs/native-abi.md`, `README.md`, `CHANGELOG.md`.

### Changed
- **Thread-Safe Runtime (`ABI v7`, links `-pthread`)**: Atomic ARC refcounts (`__atomic_*`), atomic allocation counters + CAS peak tracking, `_Thread_local` exception state / `try_depth` / isolated async `poll()` scheduler / PRNG state, and `g_gc_lock` mutex-protected GC tracking list with active-worker collection deferral (`g_active_workers > 0`).
- Bumped version to **`1.2.0`** and `JAV_RT_ABI_VERSION` to **`7`**.

## [1.1.0] - 2026-12-27

**Native Systems, C FFI, OS Integration, Shared Libraries & Cross-Module Globals (`ABI v6`).**

### Added
- **Native C FFI (`native/runtime/src/jav_sys.c` — zero `libffi-dev` dependency)**: Direct System V AMD64 dispatcher (`dlopen`/`dlsym`/`dlclose`) with validated signatures (`void`, `i64`, `i32`, `bool`, `f64`, `cstr`, `ptr`, up to 6 args). Supports `libm.so.6`, `libc.so.6`, and custom C/JAV shared libraries; retains parent `JavFfiLib` while any `JavFfiFn` is live; rejects missing symbols and mismatched signatures before calling. Mirrored in Python (`standard_library/system_mods.py`).
- **Controlled Opaque Native Pointers (`JavPtr`, `JAV_TAG_PTR = 13`)**: Explicit ownership tracking (`borrowed`, `owned`, `external`), zero-initialized `alloc`, `free` (rejecting null, double-free, and borrowed/external frees), and bounds-checked `read_i64`/`write_i64`/`read_f64`/`write_f64`/`write_text`/`read_text`.
- **Platform Abstraction Layer (`native/runtime/include/jav_platform.h`) & System Modules**: Added `os`, `process`, `environment`, `platform`, and `system` modules natively and in Python Interpreter/VM. `process.run`/`os.run` uses `fork()` + `execvp()` argument arrays (`shell=False`), timeouts with `SIGKILL`, and 4 MB output caps (**zero shell injection**).
- **Native Static & Shared Library Builds**: Added `jav build lib.jav --target static-lib` (`.a`) and `jav build lib.jav --target shared-lib` (`-fPIC` `.so` + `libjav_rt_pic.a`), exporting `jav_fn_<name>` and `jav_lib_abi_version() == 6` with build metadata.
- **Cross-Module Shared Mutable Globals (3-Way Parity)**: Added `GLOBAL_GET`/`GLOBAL_SET` IR ops + `.bss` `jav_glob_*` storage in native backend (with ARC retain/release & shutdown cleanup) and live `JavModule.env` backing in Interpreter and VM.
- **ARM64 Stage B Codegen**: Extended `native/backend/arm64_aapcs64.py` with `MOD_I64`, `POW_I64`, `LIST_*`, `DICT_*`, `TRY_*`/`EXC_*`, `CELL_*`, `CLOSURE_*`, `GLOBAL_GET`/`SET`, `GC_COLLECT`, and `STDLIB_CALL` (honestly labeled **experimental/code-gen-only** since `aarch64-linux-gnu-as`/`gcc`/`qemu-aarch64` are absent on host).
- **Debugger Metadata Sidecar**: Debug builds (`--debug`) emit `.javdebug.json` with function ranges, parameter names, and GP/XMM/stack slot locations, inspectable via `jav inspect-native <exe> --debug-info`.
- **Global Short CLI & Auto-Subfolder Lookup**: Updated `jav.py` with optional `.jav` extension and unique subfolder auto-discovery (`jav run check`, `jav test check`, `jav check check`), plus updated `editors/vscode-jav/package.json` to `1.0.0`.
- **New Docs & Benchmarks**: Added `docs/ffi-guide.md`, `docs/os-integration.md`, `docs/native-libraries.md`, `docs/thread-safety.md`, `benchmarks/benchmark_v11.py`, and `tests/test_v11_systems.py`.

### Changed
- Bumped version to **`1.1.0`** and `JAV_RT_ABI_VERSION` to **`6`** (links `-ldl`).

## [1.0.0] - 2026-12-27

**First Stable Language Release (Linux x86-64 primary native target; ARM64 experimental/partial).**

### Added
- **Official Frozen Specification & Policies**: Created [LANGUAGE_SPEC.md](LANGUAGE_SPEC.md), [docs/compatibility-v1.md](docs/compatibility-v1.md), [docs/platform-support.md](docs/platform-support.md), and [docs/security.md](docs/security.md).
- **Parameterized Native `async function`s (Cooperative State Machine)**: Lowered in `native/lowering/ast_lowering.py` + `jav_async.c` using GC-tracked `JavClosure` + `JavCell` frames (zero `ucontext`/stack switching, zero blocking, 100% ASan/LSan-clean). Supports positional parameters, return values, `await` inside async functions (auto-upgrading `await http.get`/`http.post` to nonblocking async), `try`/`catch` error propagation across suspension, balanced `try_depth`, and cancellation.
- **Native Cooperative `concurrency` Module (`ABI v5`)**: Added GC-tracked `JavChannel` (`JAV_TAG_CHANNEL = 10`), `JavMutex` (`JAV_TAG_MUTEX = 11`), and `JavSemaphore` (`JAV_TAG_SEM = 12`) to `libjav_rt.a` and `native/stdlib/module_registry.py` (single-threaded cooperative scheduler primitives — NOT OS-thread locks).
- **HTTP/1.1 Chunked Transfer Encoding & Relative Redirects (`native/runtime/src/jav_net.c`)**: Implemented strict chunked decoding (hex sizes, `;extensions`, CRLF checks, trailers, 10 MB cap, malformed-chunk rejection) and relative `Location:` redirect resolution with full SSRF IP revalidation on every hop. Updated `User-Agent` to `JAV-Native/1.0.0`.
- **DWARF CFI Unwind Frames (`--debug`)**: Added `.cfi_startproc`, `.cfi_def_cfa_offset`, `.cfi_offset`, `.cfi_def_cfa_register`, and `.cfi_endproc` to x86-64 and ARM64 debug builds (verified via `readelf --debug-dump=frames` and `decodedline`).
- **ARM64 Stage A Improvements**: Added `DIV_I64`, `ABS_I64`, `NEG_F64`, `ABS_F64`, `CMP_F64`, `CAST_F64_TO_I64`, `NOT`, `TO_BOOL`, and CFI unwind directives while honestly keeping ARM64 labeled **experimental/partial** (`aarch64-linux-gnu-as` absent on host).
- **Short English CLI Commands**: Added `jav packages` (alias `list`), `jav remove` (alias `uninstall`), and `jav help packages|install|remove`.
- **Comprehensive Release Test Suite (`tests/test_v10_release.py`)**: 11 new tests covering 3-way closure parity, HTTP chunked/redirects/SSRF-hop/TLS-cert rejection, parameterized async concurrent overlap, native cooperative `concurrency`, 2,000-task scheduler stress under ASan/LSan, `-O0/-O1/-O2` + `--no-regalloc`, DWARF + CFI frames, ARM64 Stage A, package security, and short CLI commands.

### Fixed
- **3-Way Mutable Nested Closure Parity**: Updated `Environment.assign` (`compiler/runtime.py`), `Scope.store` (`vm/memory.py`), and `bytecode/compiler.py` (`use_fast = not self.is_function and ...`) so nested closures mutate captured enclosing non-global variables identically across **Interpreter**, **VM**, and **Native** (`11 12 13`), while keeping module-level globals shadowed (`100`).
- **Fair FIFO Round-Robin Async Scheduler**: Replaced reverse-index stepping in `jav_async.c` with a rotating FIFO snapshot, added `wait_task` wakeup + cancellation cascade, and prevented deadlocks/spins on unresolvable waiters.
- **Package Symlink-Escape & Lockfile Hardening (`packages/manager.py`)**: Validated package symlinks **before** `shutil.copytree()` (preventing dereferenced copying of external files!) and validated all `jav.lock.json` field types against corruption.
- **Native Runtime GC Coverage**: Extended Bacon-Rajan cycle GC traversal and sweep in `jav_rt.c` to cover `JavTask.frame`, `JavTask.wait_task`, `JavChannel`, `JavMutex`, and `JavSemaphore`.

### Changed
- Bumped version to **`1.0.0`** and `JAV_RT_ABI_VERSION` to **`5`**.

## [0.9.0] - 2026-12-26

### Added
- **Native HTTP/HTTPS (`native/runtime/src/jav_net.c` — OpenSSL 3 + POSIX nonblocking sockets)**: `http.get`, `http.post`, `http.post_json`, `http.get_async`, `http.post_async`. Includes CRLF injection blocking, HTTP/HTTPS-only enforcement, default SSRF blocking (loopback, private, link-local, CGNAT, unspecified, multicast, IPv4-mapped IPv6), direct validated-`sockaddr` connect (DNS rebinding mitigation), redirect IP revalidation (max 5), configurable timeouts (max 120s), 10 MB body limit, TLS SNI + hostname verification, and explicit `JAV_HTTP_ALLOW_LOCALHOST=1` opt-in for local tests.
- **Native Cooperative Async Scheduler (`native/runtime/src/jav_async.c` — `JavTask`, ABI v4)**: Single-threaded POSIX `poll()` event loop driving nonblocking HTTP sockets and monotonic timers (`async.sleep`, `await`, `async.cancel`, `async.state`, `async.is_done`, `async.step`, `async.drain`). Measured **3 × 150 ms concurrent async HTTP requests completing in 153.16 ms** (vs ~450 ms serial).
- **Native `random`, `time`, and UTF-8 `text` (`native/runtime/src/jav_stdlib.c`)**: Deterministic Xoshiro256** PRNG + separate OS CSPRNG (`random.secure_int` via `/dev/urandom`); UTC + `CLOCK_MONOTONIC` time module (`nanosleep`, `gmtime_r`, `strptime`, `timegm`); UTF-8 validating `text` module clearly distinguishing byte length (`length`) from Unicode codepoint count (`char_len`), codepoint-safe `substring`, `find`, `count`.
- **Typed JSON Literal Inference**: `json.parse('<literal>')` automatically infers nested `str`, `i64`, `f64`, `bool`, `none`, `list`, and `dict` field types with zero manual annotations.
- **ARM64 Linux Backend (Partial — `native/backend/arm64_aapcs64.py`, `arm64_regalloc.py`)**: Genuine AAPCS64 assembly emission (`.arch armv8-a`, `stp`/`ldp`, `x0`–`x7`, `x19`–`x28` regalloc + verifier, DWARF `.file`/`.loc`) via `jav build --arch arm64 --emit-asm`; reports missing `aarch64-linux-gnu-as` honestly when linking without cross-toolchain.
- **Native `expect` Assertions & `jav test --engine native`**: Isolated native subprocess execution per test block with `to_equal`, `to_not_equal`, `to_be_true`, `to_be_false`, `to_be_nothing`.
- **DWARF Debug Information (`--debug`)**: Emits `.file` and `.loc` source-line tables, verified with `readelf --debug-dump=decodedline`.
- **Tests & Docs**: Added `tests/test_native_v09.py` (all 6 passing with 0 ASan/LSan leaks!), `docs/native-{http,async,arm64,debugging}.md`, and updated `docs/native-{stdlib,abi,limitations}.md`, `README.md`, and `CHANGELOG.md`.

### Fixed
- Fixed ignored `jav_rt_task_spawn()` return refcount in `jav_net.c` (`live=0` verified on all HTTP & async tasks under ASan/LSan).

### Changed
- Bumped version to `0.9.0` and `JAV_RT_ABI_VERSION` to `4` (links `-lm -lssl -lcrypto`).

## [0.8.0] - 2026-12-26

### Added
- **Native Trial-Deletion Cycle GC (`native/runtime/src/jav_rt.c` — ABI v3)**: Intrusive `JavGCHeader` tracking `JavList`, `JavDict`, `JavClosure`, and `JavCell`; Bacon-Rajan 3-pass `jav_rt_gc_collect()`, `jav_rt_gc_stats()`, `jav_rt_gc_enable/disable()`, `jav_rt_gc_print_stats()`; `JAV_RT_AUTO_GC=0` / `JAV_RT_REPORT_GC_STATS=1`. Verified under ASan/LSan collecting self-cycles, mutual `dict <-> list` cycles, and 500 `closure <-> cell` cycles (1,000 objects) to `0` live while preserving externally reachable cycles.
- **Native Exception Handling (Zero `setjmp`/`longjmp`)**: Explicit checked exception state (`jav_rt_try_push/pop`, `jav_rt_exc_{has,message,type,clear,set,rethrow}`) with `TRY_PUSH`, `TRY_POP`, `CHECK_EXC`, `EXC_TAKE`, `EXC_THROW`, `EXC_RETHROW`. Every exited scope runs deterministic ARC `RELEASE` calls; handles nested `try`/`catch`, deep multi-frame unwinding, div/mod zero, index/dict errors, `fail`, and native stdlib errors.
- **Native Closures & Mutable Capture Cells**: `JavClosure` (`JAV_TAG_CLOSURE = 7`, `fn_ptr` at offset 48) + `JavCell` (`JAV_TAG_CELL = 8`), free-variable analysis, shared mutable cell promotion, returning closures past outer frame exit, and indirect `CALL_CLOSURE`.
- **Native Standard Library (`native/runtime/src/jav_stdlib.c`, `native/stdlib/`)**: C11 `math` (`libm`, Python-matching decimal `round`), sandboxed POSIX `files` (`JAV_SANDBOX_ROOT`, `..` & symlink escape blocking, 16 MB limit), and pure-C11 recursive-descent `json` (`\uXXXX` UTF-8, escaping, line/col errors, circular-reference detection). Wired `import math`, `import files`, `import json` directly with zero Python fallback.
- **SSE2 Floating-Point Register Allocation (`native/backend/register_allocation/`)**: Added `float_intervals.py` and `float_linear_scan.py` allocating non-call-crossing `f64` intervals to `%xmm8`–`%xmm15` with verifier (`verify_float_regalloc`) rejecting reserved `%xmm0`–`%xmm7`, overlaps, and call-crossing assignments; mixed GP+XMM System V AMD64 stdlib call emitter.
- **Simple English CLI (`jav.py`, `docs/cli-guide.md`)**: Added `jav build <file.jav> [-o <exe>]` (defaults to native), `jav help <command>`, and `jav memory --native [--stats|--leaks|--gc|--gc-stats|--objects]`.
- **Shortest-Round-Trip Float Formatting**: Updated `fmt_double` (`%.15g` verified against `strtod`, falling back to `%.17g`) matching Python for both `3.14` and `10 / 3 == 3.3333333333333335`.
- **Tests, Benchmarks & Docs**: Added `tests/test_native_v08.py` (ASan/LSan cycle GC C harness + JAV cycles, exceptions, closures, native stdlib + sandbox + JSON, float regalloc, simple CLI), extended `benchmarks/benchmark_native.py` to 13 identical-workload benchmarks, and added `docs/native-{gc,exceptions,closures,stdlib,float-registers}.md` and `docs/cli-guide.md`.

### Changed
- Bumped version to `0.8.0` and `JAV_RT_ABI_VERSION` to `3`.
- Updated `native/ir/basic_blocks.py` (`CHECK_EXC` successors), `native/ir/verifier.py`, `native/ir/optimizer.py`, `native/ownership/ownership_model.py`, `native/linker/linker.py` (builds `jav_rt.c` + `jav_stdlib.c`).

## [0.7.0] - 2026-12-26

### Added
- **Ownership Model & Automatic Reference Counting (`native/ownership/`)**: Formal ownership analysis, explicit IR `RETAIN`/`RELEASE` insertion (retain-before-release on `COPY`, producer pre-release, self-assignment & `append(xs, v)` safety, prologue zero-init), and `verify_ownership` enforcing no borrowed-param release, no non-managed release, no producer aliasing, and complete release on every `RET`.
- **Native Runtime ABI v2 (`native/runtime/` — `libjav_rt.a`)**: Added `jav_rt_abi_version()`, allocation tracking (`g_live_str/list/dict`, total allocs/frees, peak live), `JAV_RT_REPORT_STATS=1` / `JAV_RT_REPORT_LEAKS=1` diagnostics, NULL-safe retain/release, use-after-free & double-free traps, `jav_rt_list_get` +1 retention, and cached ASan/LSan archive (`libjav_rt_asan.a`).
- **Native Dictionaries (`JavDict`)**: Open-addressing FNV-1a hash table preserving insertion order (`head`/`tail`/`prev`/`next`), tombstones, resizing at 70% load factor, strict `true != 1` bool/int key separation, unhashable key rejection, nested container field-type propagation (`a.b.c`), `d.field`, `d[k]`, `length`, `has_key`, `contains`/`in`/`not in`, `keys_of`, `values_of`, `for each k in d`.
- **Native Multi-Module Linking (`native/modules/`)**: Local `.jav` and `jav_packages/<name>/` dependency discovery, topological ordering, circular-import & missing-module errors, duplicate function checks, deterministic symbol mangling (`mod_<module>__<fn>`), and topological module init functions (`mod_<module>__init`).
- **Linear-Scan Register Allocation (`native/backend/register_allocation/`)**: Allocates `i64`/`bool` slots across callee-saved GP registers (`%rbx`, `%r12`–`%r15`) with loop-aware live intervals, automatic spilling, `verify_regalloc`, 16-byte stack alignment, and `--no-regalloc` CLI toggle. Measured **1.55x speedup** (64.50 ms vs 100.06 ms) on a CPU-bound 20M-iteration loop.
- **CLI & Diagnostics**: Added `jav memory --native [--stats|--leaks|--objects]` and `--no-regalloc` flag; expanded `.javbuild.json` with `abi_version`, `arc_enabled`, `regalloc_enabled`, `regalloc_stats`, `sanitize_address`, and `modules`.
- **Tests, Benchmarks & Docs**: Added `tests/test_native_v07.py` (ownership verifier, ASan/LSan stress tests, dict parity + bool!=1 + C runtime remove/clear/tombstone harness, multi-module linking, regalloc spilling & verifier), updated `benchmarks/benchmark_native.py` to use **identical workloads** across all engines with medians, and added `docs/native-ownership.md`, `docs/native-dictionaries.md`, `docs/native-modules.md`, `docs/native-register-allocation.md`, `docs/native-memory-safety.md`.

### Changed
- Bumped version to `0.7.0`.
- Protected `RETAIN`, `RELEASE`, and `DICT_*` ops in `native/ir/optimizer.py` and cleaned up 7+ stack-argument runtime calls via `_emit_rt_call`.
- Updated `tests/test_native_compiler.py` (removed dictionaries from unsupported list).

### Known Limitations
- Native cyclic garbage collection (self-referential/mutually-referential lists/dicts) is deferred.
- Valgrind and `gdb` are unavailable in this environment; memory safety was verified via GCC AddressSanitizer + LeakSanitizer (`-fsanitize=address`).

## [0.6.0] - 2026-12-26

### Added
- **JAV IR (`native/ir/`)**: Target-independent typed 3-address IR (`i64`, `f64`, `bool`, `str`, `list`, `none`, `void`) with CFG basic blocks, terminators, IR verifier (`verify_ir_module`), and readable IR disassembler (`inspect-ir`).
- **IR Optimization Pipeline (`native/ir/optimizer.py`)**: Conservative `-O0`, `-O1` (constant propagation, folding, copy propagation, constant branch folding, unreachable block elimination), and `-O2` (local CSE, dead pure def elimination) with verifier run before and after optimization.
- **Direct x86-64 Machine-Code Backend (`native/backend/x86_64_sysv.py`)**: Emits AT&T-syntax x86-64 System V AMD64 assembly directly from JAV IR (zero C/Python transpilation of user code) and assembles real ELF64 `.o` object files via GNU `as`. Supports SSE2 `f64`, pure integer ops, SysV register args + stack spill for 7+ args, and immortal `.rodata` string literals.
- **Native Runtime (`native/runtime/` — `libjav_rt.a`)**: Standalone C11 ABI library (zero Python deps) with refcounted `JavStr` and `JavList`, runtime init/shutdown, floor modulo, integer pow, formatting (`%.17g` matching Python doubles), I/O, and formatted JAV panics.
- **Native Linker & Build Metadata (`native/linker/`, `native/executable.py`)**: Safe subprocess-array build of cached `libjav_rt.a` + static linking into standalone 22.7 KB ELF64 executables with `.javbuild.json` sidecar metadata.
- **CLI Commands**: `compile --target native [-O0|-O1|-O2] [--debug] [--output <exe>]`, `run --engine native`, `inspect-ir`, `inspect-native`, `targets`.
- **Verification & Benchmarks**: `tests/test_native_compiler.py` (3-way interpreter/VM/native differential tests, unsupported-feature errors, IR verifier, and mandatory standalone ELF64 independence test with `file` + `ldd`) and `benchmarks/benchmark_native.py`.
- **Docs**: `docs/native-compiler.md`, `docs/native-runtime.md`, `docs/native-abi.md`, `docs/native-optimization.md`, `docs/native-limitations.md`.

### Changed
- Bumped version to `0.6.0`.

## [0.5.0] - 2026-12-26

### Added
- **Logical Object Model & Memory Manager (`memory/`)**:
  - Clear separation between unboxed primitives and heap-managed objects (`ObjectKind`).
  - `JavHeap`, `JavAllocator`, `MemoryLimits`, `MemoryStats`, `RootSet`, `ManagedInstance`.
  - Safe double-free detection, emergency GC retry, and `ResourceHandle`/`ResourceRegistry` explicit cleanup.
- **Mark-and-Sweep Garbage Collector (`jav_gc/`)**:
  - Iterative BFS mark-and-sweep collector (`MarkSweepGC`) handling cyclic graphs, closures, fast local slots, cached modules, and scheduler tasks.
  - Named `jav_gc/` to avoid shadowing Python's built-in `gc` module.
- **Cooperative Async/Await & Concurrency (`concurrency/` + `standard_library/concurrency_mod.py`)**:
  - Contextual `async function` and `await` expressions.
  - `JavTask`, `JavFuture`, `CancellationToken`, `CooperativeScheduler` (timers, round-robin interleaving, deadlock detection), `JavChannel`, `JavMutex`, `JavSemaphore`, and non-blocking async HTTP futures.
  - `NativeThreadBackend` abstract interface for future native OS threading.
- **VM Optimizations & `JBC v2` (Backward-Compatible with `JBC v1`)**:
  - Indexed local variable slots (`LOAD_FAST`, `STORE_FAST`) for leaf functions.
  - Safe bytecode optimizer (`bytecode/optimizer.py`): constant folding, `NOP`/dead-const removal, jump threading.
  - Flattened inner VM dispatch loop with inline integer fast paths.
  - `JBC v2` opcodes (`LOAD_FAST`, `STORE_FAST`, `MAKE_ASYNC_FUNCTION`, `AWAIT_VALUE`); serializer loads both `v1` and `v2`.
- **CLI Commands**: `memory [--stats|--objects|--gc|--limits]` and `--optimize` flag on `compile` and `run --engine vm`.
- **Docs & Examples**: `docs/memory-gc.md`, `docs/concurrency.md`, `examples/async_demo.jav`, `examples/concurrency_demo.jav`.
- **New Error Types**: `JavMemoryError`, `JavResourceError`, `JavCancelledError`.

### Changed
- Bumped version to `0.5.0`.

## [0.4.0] - 2026-12-26

### Added
- **Architecture & Language Specs**: Added `JAV_LANGUAGE_SPECIFICATION.md`, `JAV_LONG_TERM_ARCHITECTURE.md`, and `docs/bytecode-design.md`.
- **Bytecode Compiler (`bytecode/`)**:
  - Independent stack-based `JBC v1` instruction set (`OpCode` enum, source locations, opcode docs).
  - AST-to-bytecode compiler supporting variables, expressions, short-circuit `and`/`or`, `if`/`else if`/`else`, `repeat`/`while`/`for each`, `stop`/`skip` (incl. inside `try`), functions, recursion, closures, lists, dicts, optional type annotations, module imports, `try`/`catch`/`fail`, `expect`, and skipping `test` blocks on run.
  - Constant pool with `bool`/`int` distinction, human-readable disassembler, and static bytecode verifier (opcode, operand, constant index, jump bounds, function metadata, stack-depth worklist, and `POP_TRY` balance).
  - Safe `.jbc` binary serializer (`JAVB` magic, uint16 version, uint32 flags, SHA-256 integrity checksum, uint32 length, strict JSON payload — zero `pickle`).
- **Virtual Machine (`vm/`)**:
  - Separate stack-based VM with explicit operand stack, call frames, lexical scopes, closures, exception handler unwinding, readable call-stack traces, stdlib bridge, and local package imports.
- **CLI Commands**: `compile`, `run --engine <interpreter|vm>`, `run <file.jbc>`, `disassemble`, `verify`.
- **Differential Tests & Benchmarks**: Added `tests/test_bytecode_vm.py`, `tests/test_differential.py`, and `benchmarks/benchmark_vm.py`.

### Fixed
- Captured call-frame stack snapshot before exception unwinding in `VirtualMachine` so `last_stack_trace` preserves the full call stack (`<module>` → `outer` → `inner`).
- Recognized VM `JavClosure` in `jav_type_name()` and `value_matches_type()` for `function` annotations.

### Changed
- Bumped version to `0.4.0`.

## [0.3.0] - 2026-12-26

### Added
- **Optional Type System (`typechecker/`)**:
  - `let name as text = "Javed"`, `set age as number to 16`, and untyped `let x = 5` alongside full backward compatibility with `set x to 5`.
  - Function parameter and return type annotations: `function add(a as number, b as number) -> number` and `function add with a as number, b as number -> number`.
  - Supported canonical types: `text`, `number`, `decimal`, `bool`, `list`, `dict`, `none`, `function`, `module`, `any` (with aliases `string`, `int`, `float`, `boolean`, `dictionary`, `nothing`).
  - Runtime type validation on annotated assignments, re-assignments, function arguments, and return values with zero silent type conversions.
- **Automatic Formatter (`formatter/`)**:
  - Token-aware, comment-preserving formatter with round-trip parse safety check.
  - CLI: `jav format <path>`, `jav format <path> --check`, `jav format <path> --write`.
  - Supports single files and whole-project recursive formatting.
- **Static Analyzer (`analyzer/`)**:
  - Zero-execution AST analyzer checking `E001` syntax errors, `E002` undefined variables, `E003` type mismatches (including call-site parameter types and return types), `E004` misplaced `return`/`stop`/`skip`, `W001` unused variables, `W002` unused functions, `W003` unused imports, `W004` unreachable code, `W005` suspicious comparisons / constant conditions, and `W006` duplicate declarations.
  - CLI: `jav analyze <path>` and `jav analyze <path> --strict`.
- **Local Package Manager (`packages/`)**:
  - Manifest `jav.toml`, lockfile `jav.lock.json` with SHA-256 integrity hashes, and local install directory `jav_packages/`.
  - Supports local directory packages and an optional local registry directory (`--registry <dir>`, `JAV_REGISTRY`, or `[registry].path`). Does **not** pretend a public registry exists.
  - Dependency conflict detection, metadata validation, atomic copy/rollback, and zero script execution.
  - Interpreter automatically resolves `import <pkg>` from `jav_packages/<pkg>/`.
  - CLI: `jav init`, `jav install`, `jav uninstall`, `jav list`, `jav update`.
- **Built-in Testing Framework (`testing/`)**:
  - Native `test "name" ... end` blocks and `expect` assertions (`to_equal`, `to_not_equal`, `to_be`, `to_contain`, `to_be_above`, `to_be_below`, `to_be_true`, `to_be_false`, `to_be_none`).
  - Auto-discovers `tests/*.jav`, `test_*.jav`, and `*_test.jav`; isolates each test in its own child scope; non-zero exit code on failure.
  - CLI: `jav test [<path>] [--verbose]`.
- **Documentation System (`docs/`)**:
  - Comprehensive guides covering installation, language syntax, type system, stdlib & security model, developer tools, and examples.

### Changed
- Bumped version to `0.3.0`.
- Added `JavAssertionError` and `JavPackageError` subclasses to `compiler/errors.py`.

## [0.2.0] - 2026-12-26

### Added
- `files` stdlib module (sandboxed `read`, `write`, `append`, `exists`, `is_file`, `is_dir`, `make_dir`, `list_dir`).
- `json` stdlib module (`parse`, `stringify`, `read_file`, `write_file`).
- `http` stdlib module (`get`, `post` via stdlib `urllib` with URL scheme checks, CRLF header checks, timeouts, and 10 MB cap).
- `--sandbox <dir>` CLI flag on `run`.
- `JavSecurityError`, `JavFileError`, `JavDataError`, and `JavNetworkError`.

### Fixed
- Unhashable dictionary keys now raise `JavTypeError` instead of raw Python `TypeError`.
- Cyclic lists/dicts format safely as `[...]`/`{...}` instead of causing `RecursionError`.
- Parser no longer swallows `or` after `is above`/`is below`/`is greater than`/`is less than` when `equal to` is absent.
- Dictionary literals now allow keyword keys such as `{contains: true}`.
- `min_of`/`max_of` reject mixed booleans and numbers.
- Handled `OverflowError`/`ZeroDivisionError` in `**` and `math.pow`, and `OSError`/`UnicodeDecodeError` in file/module reads.

## [0.1.0] - 2026-12-26

### Added
- Custom hand-written lexer, recursive-descent parser, runtime-independent AST, and tree-walking interpreter (no `eval()`/`exec()`).
- Core language features, global built-ins, `math`/`text`/`random`/`time` modules, CLI, interactive REPL, examples, and pytest suite.
