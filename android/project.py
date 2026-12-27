"""Android project scaffolding (`jav init MyApp --platform android`) & clean."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from android.manifest import AndroidConfig, generate_manifest, validate_package_id


def _java_bootstrap(package_id: str, app_name: str) -> str:
    return f"""package {package_id};

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/**
 * Minimal generated Android Activity bootstrap & JNI bridge host for JAV v1.5.0.
 * Business logic and UI definitions live in JAV (`src/main.jav`), compiled via NDK
 * into `libjav_app.so` when Android NDK is installed. Zero WebView, zero Python.
 */
public class JavBootstrapActivity extends Activity {{
    private static boolean sNativeLoaded = false;

    static {{
        try {{
            System.loadLibrary("jav_app");
            sNativeLoaded = true;
        }} catch (UnsatisfiedLinkError ignored) {{
            sNativeLoaded = false;
        }}
    }}

    private static native void javOnCreate(JavBootstrapActivity activity);
    private static native void javOnStart();
    private static native void javOnResume();
    private static native void javOnPause();
    private static native void javOnStop();
    private static native void javOnRestart();
    private static native void javOnDestroy();
    private static native void javDispatchClick(long handleId);
    private static native String javGetOutputLog();
    private static native long javGetClickCount();

    @Override
    protected void onCreate(Bundle savedInstanceState) {{
        super.onCreate(savedInstanceState);
        ScrollView scroll = new ScrollView(this);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(48, 64, 48, 64);

        TextView title = new TextView(this);
        title.setText("{app_name}");
        title.setTextSize(24f);
        title.setTextColor(Color.parseColor("#111827"));
        layout.addView(title);

        TextView outputView = new TextView(this);
        outputView.setTextSize(15f);
        outputView.setPadding(0, 24, 0, 32);

        if (sNativeLoaded) {{
            javOnCreate(this);
            String nativeOut = javGetOutputLog();
            outputView.setText(nativeOut != null && !nativeOut.isEmpty()
                ? "Native ARM64 JAV Output:\\n\\n" + nativeOut
                : "Native ARM64 libjav_app.so executed (no output printed).");
        }} else {{
            outputView.setText("JAV v1.6.0 Android Bootstrap Shell.\\nNative libjav_app.so was not loaded.");
        }}
        layout.addView(outputView);

        TextView clickStatus = new TextView(this);
        clickStatus.setText("Native clicks: 0");
        clickStatus.setPadding(0, 8, 0, 16);
        layout.addView(clickStatus);

        Button btn = new Button(this);
        btn.setText("Trigger Native JNI Callback");
        btn.setOnClickListener(v -> {{
            if (sNativeLoaded) {{
                javDispatchClick(1L);
                clickStatus.setText("Native clicks: " + javGetClickCount());
                Toast.makeText(this, "JNI callback #" + javGetClickCount(), Toast.LENGTH_SHORT).show();
            }}
        }});
        layout.addView(btn);

        scroll.addView(layout);
        setContentView(scroll);
    }}

    @Override protected void onStart()   {{ super.onStart();   if (sNativeLoaded) javOnStart(); }}
    @Override protected void onResume()  {{ super.onResume();  if (sNativeLoaded) javOnResume(); }}
    @Override protected void onPause()   {{ super.onPause();   if (sNativeLoaded) javOnPause(); }}
    @Override protected void onStop()    {{ super.onStop();    if (sNativeLoaded) javOnStop(); }}
    @Override protected void onRestart() {{ super.onRestart(); if (sNativeLoaded) javOnRestart(); }}
    @Override protected void onDestroy() {{ if (sNativeLoaded) javOnDestroy(); super.onDestroy(); }}

    /** Called by native JNI bridge on Android UI thread. */
    public void javRunOnUiThread(final long callbackId) {{
        runOnUiThread(() -> {{
            if (sNativeLoaded) javDispatchClick(callbackId);
        }});
    }}
}}
"""


def init_android_project(
    target_dir: Path,
    *,
    app_name: str | None = None,
    package_id: str | None = None,
    force: bool = False,
) -> Path:
    """Scaffold a clean JAV Android project directory."""
    name = app_name or target_dir.name
    slug = re.sub(r"[^a-zA-Z0-9]", "", name).lower() or "javapp"
    pkg = validate_package_id(package_id or f"com.example.{slug}")
    if target_dir.exists() and (target_dir / "jav.toml").exists() and not force:
        raise FileExistsError(f"Android project already exists at '{target_dir}'. Use --force to overwrite.")

    pkg_path = Path(*pkg.split("."))
    (target_dir / "src").mkdir(parents=True, exist_ok=True)
    (target_dir / "android" / "res" / "values").mkdir(parents=True, exist_ok=True)
    (target_dir / "android" / "java" / pkg_path).mkdir(parents=True, exist_ok=True)

    cfg = AndroidConfig(app_name=name, package_id=pkg, version_name="1.0.0", version_code=1)
    (target_dir / "jav.toml").write_text(
        f'[project]\nname = "{name}"\nversion = "1.0.0"\nentry = "src/main.jav"\nplatform = "android"\n\n'
        f'[android]\nname = "{name}"\npackage = "{pkg}"\nversion = "1.0.0"\n'
        'version_code = 1\nmin_sdk = 24\ntarget_sdk = 35\n'
        'orientation = "unspecified"\nabis = ["arm64-v8a"]\npermissions = []\n',
        encoding="utf-8",
    )
    (target_dir / "src" / "main.jav").write_text(
        f'# {name} — JAV v1.5.0 Android Application\n'
        'import android\n'
        'import android_ui\n\n'
        f'show "Hello from {name} on Android!"\n',
        encoding="utf-8",
    )
    (target_dir / "android" / "AndroidManifest.xml").write_text(generate_manifest(cfg), encoding="utf-8")
    (target_dir / "android" / "res" / "values" / "strings.xml").write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <string name="app_name">{name}</string>\n</resources>\n',
        encoding="utf-8",
    )
    (target_dir / "android" / "java" / pkg_path / "JavBootstrapActivity.java").write_text(
        _java_bootstrap(pkg, name),
        encoding="utf-8",
    )
    return target_dir / "jav.toml"


def clean_android_project(project_dir: Path) -> bool:
    """Remove generated build outputs (`build/android/`) cleanly."""
    out = project_dir / "build" / "android"
    if out.exists():
        shutil.rmtree(out)
        return True
    return False
