# Android Native UI Architecture — JAV v1.5.0

Separate from Qt6 desktop GUI. Uses native Android `View` subclasses through `JavBootstrapActivity.java` and JNI (`jav_android.h`). Zero WebView/browser embedding, zero Python.
UI thread rule: all view mutations must execute via `runOnUiThread()` / `javRunOnUiThread()`.
