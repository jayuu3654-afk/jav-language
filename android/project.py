"""Android project scaffolding (`jav init MyApp --platform android` / `jav android init MyApp`) & clean."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from android.manifest import AndroidConfig, generate_manifest, validate_package_id


def _java_bootstrap(package_id: str, app_name: str) -> str:
    return f"""package {package_id};

import android.app.Activity;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.util.TypedValue;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.util.HashMap;

/**
 * Minimal generated Android Activity bootstrap & JNI bridge host for JAV v1.7.0.
 * Business logic and UI declarations live in JAV (`src/main.jav` + imported modules),
 * compiled via ARM64 AAPCS64 + NDK into `libjav_app.so`. Zero WebView, zero Python.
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

    /* Widget kinds matching `jav_android.h` */
    private static final int W_TEXT       = 1;
    private static final int W_BUTTON     = 2;
    private static final int W_INPUT      = 3;
    private static final int W_MULTILINE  = 4;
    private static final int W_CHECKBOX   = 5;
    private static final int W_RADIO      = 6;
    private static final int W_SWITCH     = 7;
    private static final int W_IMAGE      = 11;
    private static final int W_SCROLL     = 12;
    private static final int W_VERTICAL   = 13;
    private static final int W_HORIZONTAL = 14;
    private static final int W_SPACER     = 22;
    private static final int W_PANEL      = 23;

    private final HashMap<Long, View> mViews = new HashMap<>();
    private boolean mHasCustomRoot = false;

    private static native void javOnCreate(JavBootstrapActivity activity);
    private static native void javOnStart();
    private static native void javOnResume();
    private static native void javOnPause();
    private static native void javOnStop();
    private static native void javOnRestart();
    private static native void javOnDestroy();
    private static native void javDispatchClick(long handleId);
    private static native void javRunDispatch();
    private static native String javGetOutputLog();
    private static native long javGetClickCount();

    private int dpToPx(int dp) {{
        return Math.round(TypedValue.applyDimension(
                TypedValue.COMPLEX_UNIT_DIP, dp, getResources().getDisplayMetrics()));
    }}

    @Override
    protected void onCreate(Bundle savedInstanceState) {{
        super.onCreate(savedInstanceState);
        mHasCustomRoot = false;
        if (sNativeLoaded) {{
            javOnCreate(this);
        }}
        if (mHasCustomRoot) {{
            return;
        }}
        /* Fallback output screen for v1.6.0-style CLI/log-only Android apps */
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
            String nativeOut = javGetOutputLog();
            outputView.setText(nativeOut != null && !nativeOut.isEmpty()
                    ? "Native ARM64 JAV Output:\\n\\n" + nativeOut
                    : "Native ARM64 libjav_app.so executed (no output printed).");
        }} else {{
            outputView.setText("JAV v1.7.0 Android Bootstrap Shell.\\nNative libjav_app.so was not loaded.");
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
    @Override protected void onDestroy() {{
        if (sNativeLoaded) javOnDestroy();
        mViews.clear();
        mHasCustomRoot = false;
        super.onDestroy();
    }}

    /* ---------- JNI-Invoked Native Android View Operations ---------- */

    public void createView(long handleId, int kind, String text) {{
        String safe = text != null ? text : "";
        View v;
        switch (kind) {{
            case W_TEXT: {{
                TextView tv = new TextView(this);
                tv.setText(safe);
                tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f);
                v = tv;
                break;
            }}
            case W_BUTTON: {{
                Button b = new Button(this);
                b.setText(safe);
                final long hid = handleId;
                b.setOnClickListener(view -> {{
                    if (sNativeLoaded) javDispatchClick(hid);
                }});
                v = b;
                break;
            }}
            case W_INPUT: {{
                EditText et = new EditText(this);
                et.setHint(safe);
                et.setSingleLine(true);
                v = et;
                break;
            }}
            case W_MULTILINE: {{
                EditText et = new EditText(this);
                et.setHint(safe);
                et.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
                et.setMinLines(3);
                v = et;
                break;
            }}
            case W_CHECKBOX: {{
                CheckBox cb = new CheckBox(this);
                cb.setText(safe);
                final long hid = handleId;
                cb.setOnClickListener(view -> {{
                    if (sNativeLoaded) javDispatchClick(hid);
                }});
                v = cb;
                break;
            }}
            case W_RADIO: {{
                RadioButton rb = new RadioButton(this);
                rb.setText(safe);
                final long hid = handleId;
                rb.setOnClickListener(view -> {{
                    if (sNativeLoaded) javDispatchClick(hid);
                }});
                v = rb;
                break;
            }}
            case W_SWITCH: {{
                Switch sw = new Switch(this);
                sw.setText(safe);
                final long hid = handleId;
                sw.setOnClickListener(view -> {{
                    if (sNativeLoaded) javDispatchClick(hid);
                }});
                v = sw;
                break;
            }}
            case W_IMAGE: {{
                ImageView iv = new ImageView(this);
                iv.setAdjustViewBounds(true);
                if (!safe.isEmpty()) {{
                    File f = new File(safe);
                    if (f.isFile()) {{
                        iv.setImageURI(Uri.fromFile(f));
                    }}
                }}
                v = iv;
                break;
            }}
            case W_SCROLL: {{
                v = new ScrollView(this);
                break;
            }}
            case W_HORIZONTAL: {{
                LinearLayout ll = new LinearLayout(this);
                ll.setOrientation(LinearLayout.HORIZONTAL);
                v = ll;
                break;
            }}
            case W_SPACER: {{
                View sp = new View(this);
                sp.setLayoutParams(new LinearLayout.LayoutParams(dpToPx(8), dpToPx(8)));
                v = sp;
                break;
            }}
            case W_PANEL:
            case W_VERTICAL:
            default: {{
                LinearLayout ll = new LinearLayout(this);
                ll.setOrientation(LinearLayout.VERTICAL);
                v = ll;
                break;
            }}
        }}
        mViews.put(handleId, v);
    }}

    public void addViewToParent(long parentId, long childId) {{
        View p = mViews.get(parentId);
        View c = mViews.get(childId);
        if (p instanceof ViewGroup && c != null) {{
            ViewGroup oldParent = (ViewGroup) c.getParent();
            if (oldParent != null) {{
                oldParent.removeView(c);
            }}
            ((ViewGroup) p).addView(c);
        }}
    }}

    public void removeViewFromParent(long parentId, long childId) {{
        View p = mViews.get(parentId);
        View c = mViews.get(childId);
        if (p instanceof ViewGroup && c != null) {{
            ((ViewGroup) p).removeView(c);
        }}
    }}

    public void setRootView(long rootId) {{
        View root = mViews.get(rootId);
        if (root != null) {{
            ViewGroup oldParent = (ViewGroup) root.getParent();
            if (oldParent != null) {{
                oldParent.removeView(root);
            }}
            root.setFitsSystemWindows(true);
            setContentView(root);
            mHasCustomRoot = true;
        }}
    }}

    public void setViewText(long handleId, String text) {{
        View v = mViews.get(handleId);
        if (v instanceof TextView) {{
            ((TextView) v).setText(text != null ? text : "");
        }}
    }}

    public String getViewText(long handleId) {{
        View v = mViews.get(handleId);
        if (v instanceof TextView) {{
            CharSequence cs = ((TextView) v).getText();
            return cs != null ? cs.toString() : "";
        }}
        return "";
    }}

    public void setViewVisible(long handleId, boolean visible) {{
        View v = mViews.get(handleId);
        if (v != null) {{
            v.setVisibility(visible ? View.VISIBLE : View.GONE);
        }}
    }}

    public void setViewEnabled(long handleId, boolean enabled) {{
        View v = mViews.get(handleId);
        if (v != null) {{
            v.setEnabled(enabled);
        }}
    }}

    public void setViewPadding(long handleId, int padDp) {{
        View v = mViews.get(handleId);
        if (v != null) {{
            int px = dpToPx(padDp);
            v.setPadding(px, px, px, px);
        }}
    }}

    public void setViewSize(long handleId, int wDp, int hDp) {{
        View v = mViews.get(handleId);
        if (v != null) {{
            int w = wDp < 0 ? wDp : dpToPx(wDp);
            int h = hDp < 0 ? hDp : dpToPx(hDp);
            v.setLayoutParams(new LinearLayout.LayoutParams(w, h));
        }}
    }}

    public void setViewStyle(long handleId, String bgHex, String fgHex, int textSp) {{
        View v = mViews.get(handleId);
        if (v == null) return;
        if (bgHex != null && !bgHex.isEmpty()) {{
            try {{ v.setBackgroundColor(Color.parseColor(bgHex)); }} catch (IllegalArgumentException ignored) {{}}
        }}
        if (v instanceof TextView) {{
            TextView tv = (TextView) v;
            if (fgHex != null && !fgHex.isEmpty()) {{
                try {{ tv.setTextColor(Color.parseColor(fgHex)); }} catch (IllegalArgumentException ignored) {{}}
            }}
            if (textSp > 0) {{
                tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, (float) textSp);
            }}
        }}
    }}

    public void destroyView(long handleId) {{
        View v = mViews.remove(handleId);
        if (v != null && v.getParent() instanceof ViewGroup) {{
            ((ViewGroup) v.getParent()).removeView(v);
        }}
    }}

    public void postUiDispatch() {{
        runOnUiThread(() -> {{
            if (sNativeLoaded) javRunDispatch();
        }});
    }}

    /** Backward-compatible helper retained from v1.5/v1.6. */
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
    """Scaffold a clean JAV v1.7.0 Android project directory."""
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
        f'# {name} — JAV v1.7.0 Android Application\n'
        'import android\n'
        'import android_ui\n\n'
        'function main()\n'
        '    let root = android_ui.vertical(20)\n'
        f'    let heading = android_ui.text("{name}")\n'
        '    android_ui.set_style(heading, "", "#111827", 24)\n'
        '    let status = android_ui.text("Ready")\n'
        '    let btn = android_ui.button("Tap Me")\n'
        '    let clicks = 0\n\n'
        '    function on_tap()\n'
        '        set clicks to clicks + 1\n'
        '        android_ui.set_text(status, "Clicks: " + to_text(clicks))\n'
        '    end\n\n'
        '    android_ui.on_click(btn, on_tap)\n\n'
        '    android_ui.add(root, heading)\n'
        '    android_ui.add(root, status)\n'
        '    android_ui.add(root, btn)\n'
        '    android_ui.set_content(root)\n'
        'end\n\n'
        'main()\n',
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
