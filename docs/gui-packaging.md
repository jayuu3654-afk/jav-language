# Desktop Application Packaging — JAV v1.4.0

## CLI Commands

```bash
jav gui info
jav gui check
jav gui package examples/gui/desktop_app.jav --name MyApp --icon assets/jav-logo.svg --out dist/myapp
```

Creates a **Linux Desktop App Bundle** containing:
- `bin/<slug>` — compiled standalone native x86-64 ELF64 executable
- `bin/libjav_gui_qt6.so` — native Qt6 backend shared library
- `share/applications/<slug>.desktop` — freedesktop desktop entry
- `share/icons/<icon>` — copied app icon (when `--icon` is given)
- `resources/` — copied if a `resources/` folder exists next to the entry `.jav` file
- `manifest.json` — target triple, ABI version (`9`), size, and `ldd` runtime dependency report

## Honest Packaging Limitations

- **AppImage** requires external `appimagetool` (not installed on host) and is not auto-generated in v1.4.0.
- **Windows / macOS** desktop packages are unsupported.
- Runtime still relies on system Qt6 shared libraries (`libQt6Widgets.so.6`, `libQt6Gui.so.6`, `libQt6Core.so.6`).
