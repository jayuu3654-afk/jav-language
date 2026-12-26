"""Tests for the JAV v0.3.0 local package manager."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from compiler.errors import JavPackageError
from compiler.interpreter import Interpreter
from packages import PackageManager

ROOT = Path(__file__).resolve().parent.parent


def _make_pkg(
    base: Path,
    name: str,
    version: str = "1.0.0",
    *,
    entry: str = "main.jav",
    code: str | None = None,
    deps: dict[str, str] | None = None,
) -> Path:
    pkg_dir = base / name
    pkg_dir.mkdir(parents=True, exist_ok=True)
    dep_lines = "\n".join(f'{k} = "{v}"' for k, v in (deps or {}).items())
    manifest = (
        f"[package]\n"
        f'name = "{name}"\n'
        f'version = "{version}"\n'
        f'entry = "{entry}"\n'
        f'description = "Test package {name}"\n'
        f"\n[dependencies]\n{dep_lines}\n"
    )
    (pkg_dir / "jav_package.toml").write_text(manifest, encoding="utf-8")
    entry_path = pkg_dir / entry
    if entry_path.resolve().is_relative_to(pkg_dir.resolve()):
        entry_path.parent.mkdir(parents=True, exist_ok=True)
        entry_path.write_text(
            code or f'function hello(who as text) -> text\n    return "Hello " + who + " from {name}"\nend\n',
            encoding="utf-8",
        )
    return pkg_dir


def test_package_lifecycle_and_import(tmp_path: Path) -> None:
    proj = tmp_path / "app"
    proj.mkdir()
    vendor = tmp_path / "vendor"
    greeter_dir = _make_pkg(vendor, "greeter", "1.0.0")

    pm = PackageManager(proj)
    pm.init_project(name="demo-app")
    assert (proj / "jav.toml").is_file()

    installed = pm.install(str(greeter_dir))
    assert len(installed) == 1
    assert installed[0].name == "greeter"
    assert (proj / "jav_packages" / "greeter" / "main.jav").is_file()
    assert (proj / "jav.lock.json").is_file()

    # Installed package is directly importable by the JAV interpreter!
    out: list[str] = []
    interp = Interpreter(output_fn=out.append, sandbox_root=proj)
    interp.run_source('import greeter\nshow greeter.hello("Javed")\n', filename=str(proj / "app.jav"))
    assert out == ["Hello Javed from greeter"]

    # List, update, uninstall
    assert [p.name for p in pm.list_installed()] == ["greeter"]
    _make_pkg(vendor, "greeter", "1.1.0")
    updated = pm.update("greeter")
    assert updated[0].version == "1.1.0"
    pm.uninstall("greeter")
    assert pm.list_installed() == []
    assert not (proj / "jav_packages" / "greeter").exists()


def test_package_local_registry_and_conflicts(tmp_path: Path) -> None:
    proj = tmp_path / "app"
    proj.mkdir()
    reg = tmp_path / "registry"
    _make_pkg(reg, "core", "1.0.0")
    _make_pkg(reg, "plugin_a", "1.0.0", deps={"core": "^2.0.0"})

    pm = PackageManager(proj, registry_dir=reg)
    pm.init_project()

    # Missing dependency fails cleanly
    with pytest.raises(JavPackageError) as miss_exc:
        pm.install("plugin_a")
    assert "Missing dependency 'core'" in str(miss_exc.value)

    # Install core 1.0.0 then try conflicting plugin_a requiring ^2.0.0
    pm.install("core")
    with pytest.raises(JavPackageError) as conf_exc:
        pm.install("plugin_a")
    assert "Dependency conflict" in str(conf_exc.value)
    # Existing core remains intact
    assert [p.name for p in pm.list_installed()] == ["core"]


def test_package_rejects_bad_manifest_and_unsafe_entry(tmp_path: Path) -> None:
    proj = tmp_path / "app"
    proj.mkdir()
    bad_dir = tmp_path / "bad_pkgs"

    unsafe_pkg = _make_pkg(bad_dir, "evil", "1.0.0", entry="../../outside.jav")
    bad_ver_pkg = _make_pkg(bad_dir, "badver", "not-semver")

    pm = PackageManager(proj)
    pm.init_project()

    with pytest.raises(JavPackageError) as exc1:
        pm.install(str(unsafe_pkg))
    assert "Unsafe entry path" in str(exc1.value)

    with pytest.raises(JavPackageError) as exc2:
        pm.install(str(bad_ver_pkg))
    assert "Invalid version" in str(exc2.value)


def test_package_cli_commands(tmp_path: Path) -> None:
    vendor = tmp_path / "vendor"
    pkg = _make_pkg(vendor, "calc", "0.1.0")
    proj = tmp_path / "proj"
    proj.mkdir()

    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            cwd=str(proj),
            capture_output=True,
            text=True,
        )

    assert cli("init").returncode == 0
    assert cli("install", str(pkg)).returncode == 0
    assert "calc v0.1.0" in cli("list").stdout
    assert cli("update").returncode == 0
    assert cli("uninstall", "calc").returncode == 0
    assert "No packages installed" in cli("list").stdout
