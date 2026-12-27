"""Local, reproducible package manager for JAV projects.

Features:
- Uses `jav.toml` for project configuration and dependency declarations.
- Uses `jav_packages/` for installed packages (never executes install scripts).
- Uses `jav.lock.json` with SHA-256 hashes for reproducible installs.
- Supports installing from local directory paths OR a configured local registry
  folder (`JAV_REGISTRY` env var, `[registry] path = "..."` in `jav.toml`, or
  `--registry <dir>`).
- Does NOT invent or pretend to connect to a public package registry.
- Detects dependency version conflicts and rolls back cleanly on failure.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from compiler.errors import JavPackageError

MANIFEST_NAME = "jav.toml"
PACKAGE_MANIFEST_NAMES = ("jav_package.toml", "jav.toml")
PACKAGES_DIR_NAME = "jav_packages"
LOCKFILE_NAME = "jav.lock.json"

_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_PKG_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


@dataclass(frozen=True)
class PackageManifest:
    """Validated metadata loaded from a local package's manifest."""

    name: str
    version: str
    entry: str
    description: str
    source_dir: Path
    dependencies: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class InstalledPackage:
    """Entry recorded in `jav.lock.json` for an installed package."""

    name: str
    version: str
    entry: str
    source: str
    sha256: str
    dependencies: dict[str, str] = field(default_factory=dict)


def _parse_semver(version: str) -> tuple[int, int, int]:
    match = _SEMVER_RE.match(version.strip())
    if not match:
        raise JavPackageError(
            f"Invalid version '{version}': expected semantic version X.Y.Z.",
            suggestion='Example: version = "1.0.0"',
        )
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _version_satisfies(version: str, constraint: str) -> bool:
    """Check whether `version` (X.Y.Z) satisfies a constraint (`*`, `1.0.0`, `==1.0.0`, `>=1.0.0`, `^1.0.0`)."""
    c = constraint.strip()
    if not c or c == "*":
        return True
    v_tuple = _parse_semver(version)

    if c.startswith("=="):
        return v_tuple == _parse_semver(c[2:])
    if c.startswith(">="):
        return v_tuple >= _parse_semver(c[2:])
    if c.startswith("<="):
        return v_tuple <= _parse_semver(c[2:])
    if c.startswith(">"):
        return v_tuple > _parse_semver(c[1:])
    if c.startswith("<"):
        return v_tuple < _parse_semver(c[1:])
    if c.startswith("^"):
        req = _parse_semver(c[1:])
        return v_tuple[0] == req[0] and v_tuple >= req
    if _SEMVER_RE.match(c):
        return v_tuple == _parse_semver(c)
    # Path references satisfy themselves
    return True


def _validate_no_escaping_symlinks(directory: Path) -> None:
    """Reject any symlink inside a package folder that points outside the package root."""
    root = directory.resolve()
    for entry in directory.rglob("*"):
        if entry.is_symlink():
            resolved = entry.resolve()
            if not resolved.is_relative_to(root):
                raise JavPackageError(
                    f"Unsafe symlink '{entry}' escapes package directory '{directory}'.",
                    suggestion="Remove external symlinks before installing this package.",
                )


def _compute_dir_sha256(directory: Path) -> str:
    """Compute a deterministic SHA-256 digest of all regular files inside a package folder."""
    root = directory.resolve()
    digest = hashlib.sha256()
    for file_path in sorted(p for p in directory.rglob("*") if p.is_file()):
        if file_path.is_symlink():
            target = file_path.resolve()
            if not target.is_relative_to(root):
                raise JavPackageError(
                    f"Unsafe symlink '{file_path}' escapes package directory '{directory}'.",
                    suggestion="Remove external symlinks before installing this package.",
                )
        rel = file_path.relative_to(directory).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _escape_toml_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _write_jav_toml(path: Path, data: dict[str, Any]) -> None:
    lines: list[str] = []
    project = data.get("project", {})
    lines.append("[project]")
    lines.append(f'name = "{_escape_toml_str(str(project.get("name", "jav-project")))}"')
    lines.append(f'version = "{_escape_toml_str(str(project.get("version", "0.1.0")))}"')
    lines.append(f'description = "{_escape_toml_str(str(project.get("description", "A JAV project")))}"')

    registry = data.get("registry")
    if isinstance(registry, dict) and registry.get("path"):
        lines.append("")
        lines.append("[registry]")
        lines.append(f'path = "{_escape_toml_str(str(registry["path"]))}"')

    deps = data.get("dependencies", {})
    lines.append("")
    lines.append("[dependencies]")
    for name in sorted(deps.keys()):
        lines.append(f'{name} = "{_escape_toml_str(str(deps[name]))}"')

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class PackageManager:
    """Manages local JAV packages for a single project directory."""

    def __init__(self, project_root: Path | None = None, *, registry_dir: Path | None = None) -> None:
        self.project_root = (project_root or Path.cwd()).resolve()
        self.manifest_path = self.project_root / MANIFEST_NAME
        self.packages_dir = self.project_root / PACKAGES_DIR_NAME
        self.lockfile_path = self.project_root / LOCKFILE_NAME
        self._explicit_registry = registry_dir.resolve() if registry_dir is not None else None

    # ------------------------------------------------------------------
    # Manifest & lockfile helpers
    # ------------------------------------------------------------------

    def load_manifest(self) -> dict[str, Any]:
        if not self.manifest_path.is_file():
            raise JavPackageError(
                f"No '{MANIFEST_NAME}' found in {self.project_root}.",
                filename=str(self.manifest_path),
                suggestion="Run 'jav init' first to initialize this JAV project.",
            )
        try:
            return tomllib.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as err:
            raise JavPackageError(
                f"Invalid '{MANIFEST_NAME}': {err}",
                filename=str(self.manifest_path),
                suggestion="Fix the TOML syntax in jav.toml and try again.",
            )

    def load_lockfile(self) -> dict[str, InstalledPackage]:
        if not self.lockfile_path.is_file():
            return {}
        try:
            raw = json.loads(self.lockfile_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            raise JavPackageError(
                f"Invalid lockfile '{LOCKFILE_NAME}': {err}",
                filename=str(self.lockfile_path),
                suggestion="Delete jav.lock.json and run 'jav install' to regenerate it.",
            )
        if not isinstance(raw, dict) or not isinstance(raw.get("packages", {}), dict):
            raise JavPackageError(
                f"Corrupted lockfile '{LOCKFILE_NAME}': expected JSON object with 'packages' map.",
                filename=str(self.lockfile_path),
                suggestion="Delete jav.lock.json and run 'jav install' to regenerate it.",
            )
        packages: dict[str, InstalledPackage] = {}
        required_keys = ("name", "version", "entry", "source", "sha256")
        for name, info in raw.get("packages", {}).items():
            if not isinstance(name, str) or not isinstance(info, dict):
                raise JavPackageError(
                    f"Corrupted lockfile entry '{name}' in '{LOCKFILE_NAME}'.",
                    filename=str(self.lockfile_path),
                    suggestion="Delete jav.lock.json and run 'jav install' to regenerate it.",
                )
            for rk in required_keys:
                if not isinstance(info.get(rk), str):
                    raise JavPackageError(
                        f"Corrupted lockfile entry '{name}': missing or invalid field '{rk}'.",
                        filename=str(self.lockfile_path),
                        suggestion="Delete jav.lock.json and run 'jav install' to regenerate it.",
                    )
            deps_raw = info.get("dependencies", {})
            if not isinstance(deps_raw, dict):
                raise JavPackageError(
                    f"Corrupted lockfile entry '{name}': 'dependencies' must be an object.",
                    filename=str(self.lockfile_path),
                    suggestion="Delete jav.lock.json and run 'jav install' to regenerate it.",
                )
            packages[name] = InstalledPackage(
                name=info["name"],
                version=info["version"],
                entry=info["entry"],
                source=info["source"],
                sha256=info["sha256"],
                dependencies={str(k): str(v) for k, v in deps_raw.items()},
            )
        return packages

    def _save_lockfile(self, installed: dict[str, InstalledPackage]) -> None:
        payload = {
            "lock_version": 1,
            "packages": {
                name: {
                    "name": pkg.name,
                    "version": pkg.version,
                    "entry": pkg.entry,
                    "source": pkg.source,
                    "sha256": pkg.sha256,
                    "dependencies": dict(sorted(pkg.dependencies.items())),
                }
                for name, pkg in sorted(installed.items())
            },
        }
        self.lockfile_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def _get_registry_dir(self, manifest: dict[str, Any] | None = None) -> Path | None:
        if self._explicit_registry is not None:
            return self._explicit_registry
        env_reg = os.environ.get("JAV_REGISTRY")
        if env_reg:
            return Path(env_reg).resolve()
        if manifest and isinstance(manifest.get("registry"), dict):
            reg_path = manifest["registry"].get("path")
            if isinstance(reg_path, str) and reg_path.strip():
                p = Path(reg_path)
                return (p if p.is_absolute() else (self.project_root / p)).resolve()
        return None

    # ------------------------------------------------------------------
    # Package discovery & validation
    # ------------------------------------------------------------------

    def read_package_manifest(self, pkg_dir: Path) -> PackageManifest:
        if not pkg_dir.is_dir():
            raise JavPackageError(
                f"Package folder not found: '{pkg_dir}'.",
                suggestion="Provide a path to a local JAV package folder containing jav_package.toml or jav.toml.",
            )

        manifest_file: Path | None = None
        for candidate_name in PACKAGE_MANIFEST_NAMES:
            cand = pkg_dir / candidate_name
            if cand.is_file():
                manifest_file = cand
                break

        if manifest_file is None:
            raise JavPackageError(
                f"Package at '{pkg_dir}' is missing a manifest (jav_package.toml or jav.toml).",
                suggestion='Add a jav_package.toml with [package] name, version, and entry fields.',
            )

        try:
            raw = tomllib.loads(manifest_file.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as err:
            raise JavPackageError(
                f"Invalid package manifest '{manifest_file}': {err}",
                suggestion="Fix the TOML syntax in the package manifest.",
            )

        section = raw.get("package") or raw.get("project")
        if not isinstance(section, dict):
            raise JavPackageError(
                f"Package manifest '{manifest_file}' must contain a [package] section.",
                suggestion='Add [package] with name, version, and entry = "main.jav".',
            )

        name = section.get("name")
        version = section.get("version")
        entry = section.get("entry", "main.jav")
        description = str(section.get("description", ""))

        if not isinstance(name, str) or not _PKG_NAME_RE.match(name):
            raise JavPackageError(
                f"Invalid package name '{name}' in '{manifest_file}'.",
                suggestion="Package names must start with a letter and contain only letters, digits, '-' or '_'.",
            )
        if not isinstance(version, str):
            raise JavPackageError(
                f"Missing or invalid version in '{manifest_file}'.",
                suggestion='Specify a semantic version like version = "1.0.0".',
            )
        _parse_semver(version)

        if not isinstance(entry, str) or not entry.strip():
            raise JavPackageError(
                f"Invalid entry file '{entry}' in '{manifest_file}'.",
                suggestion='Specify entry = "main.jav".',
            )
        entry_path = (pkg_dir / entry).resolve()
        if not entry_path.is_relative_to(pkg_dir.resolve()):
            raise JavPackageError(
                f"Unsafe entry path '{entry}' escapes package directory '{pkg_dir}'.",
                suggestion="Entry path must stay inside the package directory.",
            )
        if not entry_path.is_file():
            raise JavPackageError(
                f"Entry file '{entry}' not found inside package '{name}'.",
                suggestion=f"Create '{entry}' in '{pkg_dir}' or update the entry field.",
            )

        raw_deps = raw.get("dependencies", {})
        if not isinstance(raw_deps, dict):
            raise JavPackageError(
                f"[dependencies] in '{manifest_file}' must be a table of name = \"constraint\".",
            )
        deps: dict[str, str] = {}
        for dep_name, constraint in raw_deps.items():
            if not isinstance(dep_name, str) or not isinstance(constraint, str):
                raise JavPackageError(f"Invalid dependency entry in '{manifest_file}'.")
            deps[dep_name] = constraint

        return PackageManifest(
            name=name,
            version=version,
            entry=entry,
            description=description,
            source_dir=pkg_dir.resolve(),
            dependencies=deps,
        )

    def _resolve_package_source(self, spec: str, manifest: dict[str, Any]) -> Path:
        # 1. Direct local folder path
        candidate = Path(spec)
        resolved = (candidate if candidate.is_absolute() else (self.project_root / candidate)).resolve()
        if resolved.is_dir():
            return resolved

        # 2. Local registry folder (`registry/<name>/`)
        registry = self._get_registry_dir(manifest)
        if registry is not None:
            reg_pkg = (registry / spec).resolve()
            if reg_pkg.is_relative_to(registry) and reg_pkg.is_dir():
                return reg_pkg
            raise JavPackageError(
                f"Package '{spec}' not found in local registry '{registry}'.",
                suggestion="Check the package name or install from a local path: jav install ./path/to/pkg",
            )

        raise JavPackageError(
            f"Package '{spec}' not found locally and no local registry is configured.",
            suggestion="Install from a local directory (jav install ./path/to/pkg) or set JAV_REGISTRY / [registry].path in jav.toml. (JAV does not have a public registry yet.)",
        )

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    def init_project(self, *, name: str | None = None, force: bool = False) -> Path:
        """Create a `jav.toml` project manifest in `project_root`."""
        if self.manifest_path.exists() and not force:
            raise JavPackageError(
                f"Project already initialized: '{self.manifest_path}' already exists.",
                suggestion="Edit jav.toml directly or pass --force to overwrite it.",
            )
        project_name = name or self.project_root.name.replace(" ", "-").lower()
        data: dict[str, Any] = {
            "project": {
                "name": project_name,
                "version": "0.1.0",
                "description": "A JAV project",
            },
            "dependencies": {},
        }
        _write_jav_toml(self.manifest_path, data)
        self.packages_dir.mkdir(exist_ok=True)
        return self.manifest_path

    def install(self, spec: str | None = None) -> list[PackageManifest]:
        """Install a single local package or reproduce all dependencies from `jav.toml`."""
        manifest = self.load_manifest()
        deps_table: dict[str, str] = dict(manifest.get("dependencies", {}))
        lock = self.load_lockfile()

        specs: list[str]
        if spec is not None:
            specs = [spec]
        else:
            if not deps_table:
                return []
            specs = list(deps_table.values())

        # Stage and validate everything before mutating jav_packages/ or jav.toml
        to_install: list[PackageManifest] = []
        planned_versions: dict[str, str] = {n: p.version for n, p in lock.items()}

        for item_spec in specs:
            pkg_dir = self._resolve_package_source(item_spec, manifest)
            pkg_meta = self.read_package_manifest(pkg_dir)

            # Check conflicts with existing lockfile constraints
            for existing_name, existing_pkg in lock.items():
                if existing_name == pkg_meta.name:
                    continue
                if pkg_meta.name in existing_pkg.dependencies:
                    constraint = existing_pkg.dependencies[pkg_meta.name]
                    if not _version_satisfies(pkg_meta.version, constraint):
                        raise JavPackageError(
                            f"Dependency conflict: '{existing_name}' requires '{pkg_meta.name}' {constraint}, "
                            f"but found version {pkg_meta.version}.",
                            suggestion="Install a compatible package version or update the conflicting dependency.",
                        )

            # Validate package's own declared dependencies against planned/installed versions
            for dep_name, constraint in pkg_meta.dependencies.items():
                if dep_name in planned_versions:
                    have_ver = planned_versions[dep_name]
                    if not _version_satisfies(have_ver, constraint):
                        raise JavPackageError(
                            f"Dependency conflict: '{pkg_meta.name}' requires '{dep_name}' {constraint}, "
                            f"but version {have_ver} is installed.",
                            suggestion=f"Update '{dep_name}' to satisfy '{constraint}' first.",
                        )
                else:
                    raise JavPackageError(
                        f"Missing dependency '{dep_name}' ({constraint}) required by '{pkg_meta.name}'.",
                        suggestion=f"Install '{dep_name}' first before installing '{pkg_meta.name}'.",
                    )

            planned_versions[pkg_meta.name] = pkg_meta.version
            to_install.append(pkg_meta)

        # Apply installation atomically per package (copy without executing any scripts!)
        self.packages_dir.mkdir(exist_ok=True)
        backup_dirs: list[tuple[Path, Path | None]] = []
        created_dirs: list[Path] = []
        try:
            for pkg_meta in to_install:
                dest = self.packages_dir / pkg_meta.name
                backup: Path | None = None
                if dest.exists():
                    backup = self.packages_dir / f".{pkg_meta.name}.bak"
                    if backup.exists():
                        shutil.rmtree(backup)
                    dest.rename(backup)
                    backup_dirs.append((dest, backup))
                else:
                    created_dirs.append(dest)

                _validate_no_escaping_symlinks(pkg_meta.source_dir)
                shutil.copytree(
                    pkg_meta.source_dir,
                    dest,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", ".venv", "*.pyc"),
                )
                sha = _compute_dir_sha256(dest)
                lock[pkg_meta.name] = InstalledPackage(
                    name=pkg_meta.name,
                    version=pkg_meta.version,
                    entry=pkg_meta.entry,
                    source=str(pkg_meta.source_dir),
                    sha256=sha,
                    dependencies=pkg_meta.dependencies,
                )
                # Record relative path in jav.toml if inside project root, otherwise absolute path
                try:
                    rel_source = pkg_meta.source_dir.relative_to(self.project_root).as_posix()
                except ValueError:
                    rel_source = str(pkg_meta.source_dir)
                deps_table[pkg_meta.name] = rel_source

            manifest["dependencies"] = deps_table
            _write_jav_toml(self.manifest_path, manifest)
            self._save_lockfile(lock)

            # Remove backups after commit succeeds
            for _, backup in backup_dirs:
                if backup and backup.exists():
                    shutil.rmtree(backup)
        except Exception:
            # Roll back partially copied packages
            for created in created_dirs:
                if created.exists():
                    shutil.rmtree(created)
            for dest, backup in backup_dirs:
                if dest.exists():
                    shutil.rmtree(dest)
                if backup and backup.exists():
                    backup.rename(dest)
            raise

        return to_install

    def uninstall(self, name: str) -> InstalledPackage:
        """Remove an installed package from `jav_packages/`, `jav.toml`, and `jav.lock.json`."""
        manifest = self.load_manifest()
        lock = self.load_lockfile()
        if name not in lock and not (self.packages_dir / name).exists():
            raise JavPackageError(
                f"Package '{name}' is not installed.",
                suggestion="Run 'jav list' to see installed packages.",
            )

        # Prevent removing a package still required by another installed package
        for other_name, other_pkg in lock.items():
            if other_name != name and name in other_pkg.dependencies:
                raise JavPackageError(
                    f"Cannot uninstall '{name}': required by installed package '{other_name}'.",
                    suggestion=f"Uninstall '{other_name}' first.",
                )

        removed = lock.pop(name, None)
        pkg_dir = self.packages_dir / name
        if pkg_dir.exists():
            shutil.rmtree(pkg_dir)

        deps = dict(manifest.get("dependencies", {}))
        deps.pop(name, None)
        manifest["dependencies"] = deps
        _write_jav_toml(self.manifest_path, manifest)
        self._save_lockfile(lock)

        if removed is None:
            return InstalledPackage(name=name, version="unknown", entry="", source="", sha256="")
        return removed

    def list_installed(self) -> list[InstalledPackage]:
        """Return all installed packages sorted by name."""
        lock = self.load_lockfile()
        return [lock[name] for name in sorted(lock.keys())]

    def update(self, name: str | None = None) -> list[PackageManifest]:
        """Re-install installed packages from their recorded local sources."""
        lock = self.load_lockfile()
        if not lock:
            return []
        targets = [name] if name is not None else sorted(lock.keys())
        updated: list[PackageManifest] = []
        for pkg_name in targets:
            if pkg_name not in lock:
                raise JavPackageError(
                    f"Package '{pkg_name}' is not installed.",
                    suggestion="Run 'jav list' to see installed packages.",
                )
            source = lock[pkg_name].source
            updated.extend(self.install(source))
        return updated
