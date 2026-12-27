# Android Permissions — JAV v1.5.0

Declare permissions explicitly in `jav.toml`:
```toml
[android]
permissions = ["internet", "camera", "notifications"]
```
Supported aliases (`ANDROID_PERMISSION_MAP` in `android/manifest.py`): `internet`, `network_state`, `camera`, `microphone`, `location`, `notifications`, `bluetooth`, `nearby_devices`, `media_images`, `media_video`, `vibrate`.
Zero permissions are requested automatically. Runtime permission prompt flow requires NDK + Android device.
