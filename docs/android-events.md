# Android Events & Input — JAV v1.5.0

Lifecycle callbacks (`on_create`, `on_start`, `on_resume`, `on_pause`, `on_stop`, `on_restart`, `on_destroy`) and UI click callbacks route through `JavBootstrapActivity.java` → JNI (`jav_android_jni.c`). Full touch/gesture/swipe/back-navigation bindings await Android NDK linking.
