"""JAV v1.5.0 Native Android toolchain, project scaffolding, APK builder & ADB helpers."""

from android.adb import AdbDevice, install_apk, launch_app, list_devices, read_logcat
from android.builder import AndroidBuildResult, build_android_apk, inspect_apk
from android.manifest import (
    ANDROID_PERMISSION_MAP,
    AndroidConfig,
    generate_manifest,
    load_android_config,
    validate_package_id,
)
from android.project import clean_android_project, init_android_project
from android.toolchain import AndroidToolchainReport, detect_android_toolchain, format_doctor_report

__all__ = [
    "ANDROID_PERMISSION_MAP",
    "AdbDevice",
    "AndroidBuildResult",
    "AndroidConfig",
    "AndroidToolchainReport",
    "build_android_apk",
    "clean_android_project",
    "detect_android_toolchain",
    "format_doctor_report",
    "generate_manifest",
    "init_android_project",
    "inspect_apk",
    "install_apk",
    "launch_app",
    "list_devices",
    "load_android_config",
    "read_logcat",
    "validate_package_id",
]
