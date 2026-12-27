"""Android project configuration & safe AndroidManifest.xml generator."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import quoteattr

# Explicit permission aliases -> official Android manifest permission constants.
# Never auto-requests any permission unless explicitly listed in project config.
ANDROID_PERMISSION_MAP: dict[str, str] = {
    "internet": "android.permission.INTERNET",
    "network_state": "android.permission.ACCESS_NETWORK_STATE",
    "camera": "android.permission.CAMERA",
    "microphone": "android.permission.RECORD_AUDIO",
    "location": "android.permission.ACCESS_FINE_LOCATION",
    "notifications": "android.permission.POST_NOTIFICATIONS",
    "bluetooth": "android.permission.BLUETOOTH_CONNECT",
    "nearby_devices": "android.permission.NEARBY_WIFI_DEVICES",
    "media_images": "android.permission.READ_MEDIA_IMAGES",
    "media_video": "android.permission.READ_MEDIA_VIDEO",
    "vibrate": "android.permission.VIBRATE",
}

_PKG_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)+$")
_VALID_ORIENTATIONS = {"unspecified", "portrait", "landscape", "sensor", "fullSensor"}


def validate_package_id(package_id: str) -> str:
    """Validate an Android applicationId (e.g. `com.example.myapp`)."""
    pkg = package_id.strip()
    if not _PKG_RE.match(pkg):
        raise ValueError(
            f"Invalid Android package id '{package_id}' "
            "(expected reverse-domain format like 'com.example.myapp')."
        )
    return pkg


@dataclass(frozen=True)
class AndroidConfig:
    """Declarative Android app metadata loaded from `jav.toml`."""

    app_name: str
    package_id: str
    version_name: str = "1.0.0"
    version_code: int = 1
    min_sdk: int = 24
    target_sdk: int = 35
    orientation: str = "unspecified"
    permissions: tuple[str, ...] = field(default_factory=tuple)
    abis: tuple[str, ...] = ("arm64-v8a",)
    entry: str = "src/main.jav"

    def validate(self) -> None:
        if not self.app_name.strip():
            raise ValueError("Android app_name cannot be empty.")
        validate_package_id(self.package_id)
        if self.version_code < 1:
            raise ValueError("version_code must be >= 1.")
        if self.min_sdk < 21 or self.target_sdk < self.min_sdk:
            raise ValueError(f"Invalid SDK range: min_sdk={self.min_sdk}, target_sdk={self.target_sdk}.")
        if self.orientation not in _VALID_ORIENTATIONS:
            raise ValueError(f"Invalid orientation '{self.orientation}'.")
        for perm in self.permissions:
            if perm not in ANDROID_PERMISSION_MAP and not perm.startswith("android.permission."):
                raise ValueError(f"Unknown Android permission '{perm}'.")


def resolve_permissions(perms: tuple[str, ...]) -> list[str]:
    """Expand friendly permission names to canonical `android.permission.*` strings."""
    out: list[str] = []
    for p in perms:
        full = ANDROID_PERMISSION_MAP.get(p, p)
        if full not in out:
            out.append(full)
    return out


def generate_manifest(cfg: AndroidConfig) -> str:
    """Generate a valid, minimal AndroidManifest.xml with only explicitly declared permissions."""
    cfg.validate()
    perm_lines = [
        f'    <uses-permission android:name={quoteattr(p)} />'
        for p in resolve_permissions(cfg.permissions)
    ]
    perm_block = ("\n" + "\n".join(perm_lines) + "\n") if perm_lines else ""
    act_class = f"{cfg.package_id}.JavBootstrapActivity"
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<manifest xmlns:android="http://schemas.android.com/apk/res/android"\n'
        f'    package={quoteattr(cfg.package_id)}\n'
        f'    android:versionCode={quoteattr(str(cfg.version_code))}\n'
        f'    android:versionName={quoteattr(cfg.version_name)}>\n'
        f'{perm_block}\n'
        f'    <uses-sdk android:minSdkVersion={quoteattr(str(cfg.min_sdk))}'
        f' android:targetSdkVersion={quoteattr(str(cfg.target_sdk))} />\n\n'
        '    <application\n'
        f'        android:label={quoteattr(cfg.app_name)}\n'
        '        android:allowBackup="false">\n'
        '        <activity\n'
        f'            android:name={quoteattr(act_class)}\n'
        f'            android:screenOrientation={quoteattr(cfg.orientation)}\n'
        '            android:configChanges="orientation|screenSize|keyboardHidden"\n'
        '            android:exported="true">\n'
        '            <intent-filter>\n'
        '                <action android:name="android.intent.action.MAIN" />\n'
        '                <category android:name="android.intent.category.LAUNCHER" />\n'
        '            </intent-filter>\n'
        '        </activity>\n'
        '    </application>\n'
        '</manifest>\n'
    )


def load_android_config(project_dir: Path) -> AndroidConfig:
    """Load `[project]` + `[android]` config from `<project_dir>/jav.toml`."""
    manifest_file = project_dir / "jav.toml"
    if not manifest_file.is_file():
        raise FileNotFoundError(f"Missing jav.toml in '{project_dir}'.")
    data = tomllib.loads(manifest_file.read_text(encoding="utf-8"))
    proj = data.get("project", {})
    and_cfg = data.get("android", {})
    cfg = AndroidConfig(
        app_name=str(and_cfg.get("name", proj.get("name", project_dir.name))),
        package_id=str(and_cfg.get("package", f"com.example.{re.sub(r'[^a-zA-Z0-9]', '', project_dir.name).lower() or 'javapp'}")),
        version_name=str(and_cfg.get("version", proj.get("version", "1.0.0"))),
        version_code=int(and_cfg.get("version_code", 1)),
        min_sdk=int(and_cfg.get("min_sdk", 24)),
        target_sdk=int(and_cfg.get("target_sdk", 35)),
        orientation=str(and_cfg.get("orientation", "unspecified")),
        permissions=tuple(str(p) for p in and_cfg.get("permissions", ())),
        abis=tuple(str(a) for a in and_cfg.get("abis", ("arm64-v8a",))),
        entry=str(proj.get("entry", "src/main.jav")),
    )
    cfg.validate()
    return cfg
