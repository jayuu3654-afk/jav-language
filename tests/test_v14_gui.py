"""Comprehensive JAV v1.4.0 native GUI tests (Qt 6.8.2 backend, headless offscreen).

Runs compiled native x86-64 executables with `QT_QPA_PLATFORM=offscreen` — no physical
monitor or Xvfb required, while exercising the real Qt6 widgets, layouts, events,
QPainter PNG export, themes, clipboard, worker-to-UI dispatch, and CLI packaging.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from native.executable import compile_to_native
from native.linker import ensure_gui_backend

ROOT = Path(__file__).resolve().parent.parent


def _gui_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    so = ensure_gui_backend()
    assert so is not None and so.is_file(), "Qt6 GUI backend library missing"
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["JAV_GUI_BACKEND_LIB"] = str(so.resolve())
    if extra:
        env.update(extra)
    return env


def _compile_and_run_gui(
    tmp_path: Path,
    source: str,
    *,
    name: str = "gui_app",
    expect_ok: bool = True,
) -> subprocess.CompletedProcess[str]:
    src = tmp_path / f"{name}.jav"
    exe = tmp_path / name
    src.write_text(source, encoding="utf-8")
    compile_to_native(src, output_path=exe, opt_level=1)
    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30, env=_gui_env())
    if expect_ok:
        assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return proc


def test_gui_windows_multiwindow_and_invalid_handles(tmp_path: Path) -> None:
    code = """
import gui

show gui.backend()
show gui.platform()
show gui.is_ui_thread()

set w1 to gui.create_window("Main Window", 900, 600, 1)
set w2 to gui.create_window("Second Window", 400, 300, 0)
show w1.get_title()
w1.set_title("Renamed Main")
show w1.get_title()
w1.resize(800, 500)
w1.set_min_size(200, 150)
w1.set_max_size(1920, 1080)
w1.show()
w2.show()
gui.poll(10)
show w1.is_visible()
show w2.is_visible()
set sz to w1.size()
show sz["width"]
show sz["height"]
w1.minimize()
w1.maximize()
w1.restore()
w1.fullscreen(1)
w1.fullscreen(0)
w1.hide()
show w1.is_visible()
w1.destroy()
w2.destroy()

try
    w1.show()
    show "UNEXPECTED"
catch err
    show "destroyed-window-caught"
end

try
    set bad to gui.create_window("Bad", -5, 100, 1)
catch err
    show "invalid-size-caught"
end
"""
    proc = _compile_and_run_gui(tmp_path, code, name="win_test")
    lines = proc.stdout.strip().splitlines()
    assert lines[0] == "qt6"
    assert lines[1] == "offscreen"
    assert lines[2] == "true"
    assert lines[3] == "Main Window"
    assert lines[4] == "Renamed Main"
    assert lines[5] == "true"
    assert lines[6] == "true"
    assert int(lines[7]) > 0 and int(lines[8]) > 0
    assert lines[9] == "false"
    assert lines[10] == "destroyed-window-caught"
    assert lines[11] == "invalid-size-caught"


def test_gui_all_17_widgets_layouts_and_accessibility(tmp_path: Path) -> None:
    code = """
import gui

set win to gui.create_window("Widgets", 800, 600, 1)
set root to gui.vertical(8, 12)
set hbox to gui.horizontal(6, 4)
set grid to gui.grid(4, 4)
set fxd to gui.fixed()

set lbl to gui.label("Hello")
set btn to gui.button("Go")
set inp to gui.input("placeholder")
set ta to gui.textarea("line1")
set chk to gui.checkbox("Check")
set rad to gui.radio("Radio")
set dd to gui.dropdown()
set sl to gui.slider(0, 50)
set pb to gui.progress(0, 100)
set img to gui.image("")
set scr to gui.scroll()
set lst to gui.list()
set tbl to gui.table(2, 2)
set sep to gui.separator("horizontal")
set tabs to gui.tabs()
set mnu to gui.menu("File")
set tb to gui.toolbar("Main")

inp.set_text("Javed")
show inp.get_text()
ta.set_text("multi\\nline")
show ta.get_text()
chk.set_checked(1)
show chk.is_checked()
rad.set_checked(1)
show rad.is_checked()
dd.add_item("A")
dd.add_item("B")
dd.set_selected(1)
show dd.item_count()
show dd.get_selected()
sl.set_value(25)
show sl.get_value()
pb.set_value(75)
show pb.get_value()
lst.add_item("Item1")
show lst.item_count()
tbl.set_header(0, "Name")
tbl.set_cell(0, 0, "JAV")
show tbl.get_cell(0, 0)
lbl.set_accessible("Status label", "Displays status", "status")
lbl.set_tooltip("Help tip")
btn.set_style("color: white; background: #3366ff; border-radius: 6px; padding: 4px;")
btn.set_enabled(0)
show btn.is_enabled()
btn.set_enabled(1)
show btn.is_enabled()

scr.set_child(img)
tabs.add_tab("One", sep)
hbox.add(lbl)
hbox.add(btn)
grid.add_grid(inp, 0, 0)
grid.add_grid(ta, 0, 1)
fxd.place(chk, 10, 10, 100, 30)

root.add(hbox)
root.add(grid)
root.add(fxd)
root.add(rad)
root.add(dd)
root.add(sl)
root.add(pb)
root.add(scr)
root.add(lst)
root.add(tbl)
root.add(tabs)
win.add_menu(mnu)
win.add_toolbar(tb)
win.set_content(root)
gui.set_theme("dark")
gui.set_theme("light")
gui.set_theme("system")

try
    gui.set_theme("neon-invalid")
catch err
    show "bad-theme-caught"
end

win.destroy()
"""
    proc = _compile_and_run_gui(tmp_path, code, name="widgets_test")
    assert proc.stdout.strip().splitlines() == [
        "Javed",
        "multi",
        "line",
        "true",
        "true",
        "2",
        "1",
        "25",
        "75",
        "1",
        "JAV",
        "false",
        "true",
        "bad-theme-caught",
    ]


def test_gui_events_closures_and_ui_thread_dispatch(tmp_path: Path) -> None:
    code = """
import gui
import thread
import atomic

function bad_worker
    try
        set x to gui.label("illegal")
        return 0
    catch err
        return 1
    end
end

function good_worker(done as atomic_i64) -> number
    thread.sleep(20)
    done.store(1)
    return 1
end

function main
    set win to gui.create_window("Events", 400, 240, 1)
    set status to gui.label("initial")
    set btn to gui.button("Press")
    set clicks to 0

    function on_btn
        set clicks to clicks + 1
        status.set_text("clicked")
    end

    btn.on_click(on_btn)
    btn.emit_click()
    btn.emit_click()
    show clicks
    show status.get_text()

    # Direct widget creation/mutation from background OS thread MUST raise GUIThreadError!
    set h_bad to thread.spawn(bad_worker)
    show thread.join(h_bad)

    # Safe worker -> UI thread dispatch via gui.dispatch()
    set done to atomic.i64(0)
    function on_worker_done
        status.set_text("from-worker")
    end

    set h_ok to thread.spawn(good_worker, done)
    thread.join(h_ok)
    show done.load()
    gui.dispatch(on_worker_done)
    gui.poll(50)
    show status.get_text()

    win.destroy()
    return 0
end

main()
"""
    proc = _compile_and_run_gui(tmp_path, code, name="events_dispatch_test")
    assert proc.stdout.strip().splitlines() == [
        "2",
        "clicked",
        "1",
        "1",
        "from-worker",
    ]


def test_gui_drawing_canvas_png_and_clipboard(tmp_path: Path) -> None:
    png_out = tmp_path / "render.png"
    code = f"""
import gui

set cv to gui.canvas(320, 240)
cv.clear("#ffffff")
cv.save()
cv.translate(10.0, 10.0)
cv.draw_rect(10.0, 10.0, 120.0, 80.0, "#3366ff")
cv.draw_rounded_rect(150.0, 10.0, 120.0, 80.0, 12.0, "#22c55e")
cv.draw_circle(160.0, 160.0, 40.0, "#ffcc00")
cv.draw_line(0.0, 0.0, 280.0, 200.0, "#111111", 2.0)
cv.draw_text("JAV v1.4", 20.0, 200.0, "#111111", 16.0)
cv.restore()
show cv.render_png("{png_out.as_posix()}")

gui.clipboard_set("hello jav clipboard")
show gui.clipboard_get()
"""
    proc = _compile_and_run_gui(tmp_path, code, name="canvas_clip_test")
    assert proc.stdout.strip().splitlines() == ["true", "hello jav clipboard"]
    assert png_out.is_file()
    raw = png_out.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(raw) > 500


def test_gui_all_examples_compile_natively(tmp_path: Path) -> None:
    examples_dir = ROOT / "examples" / "gui"
    files = sorted(examples_dir.glob("*.jav"))
    assert len(files) == 7
    for ex in files:
        out_bin = tmp_path / ex.stem
        res = compile_to_native(ex, output_path=out_bin, opt_level=1)
        assert res.executable_path.is_file()
        assert res.abi_version == 9


def test_cli_gui_info_check_help_and_package(tmp_path: Path) -> None:
    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )

    assert "2.0.0" in cli("version").stdout
    h = cli("help", "gui")
    assert h.returncode == 0
    assert "jav gui info" in h.stdout

    info = cli("gui", "info")
    assert info.returncode == 0
    assert "backend:    qt6" in info.stdout
    assert "6.8.2" in info.stdout

    chk = cli("gui", "check")
    assert chk.returncode == 0

    out_dir = tmp_path / "bundle"
    icon = ROOT / "assets" / "jav-logo.svg"
    pkg = cli(
        "gui", "package",
        str(ROOT / "examples" / "gui" / "hello_world.jav"),
        "--name", "HelloJAV",
        "--icon", str(icon),
        "--out", str(out_dir),
    )
    assert pkg.returncode == 0, pkg.stderr
    assert (out_dir / "bin" / "hellojav").is_file()
    assert (out_dir / "bin" / "libjav_gui_qt6.so").is_file()
    assert (out_dir / "share" / "applications" / "hellojav.desktop").is_file()
    assert (out_dir / "share" / "icons" / "jav-logo.svg").is_file()
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["format"] == "linux-desktop-bundle"
    assert manifest["abi_version"] == 9
