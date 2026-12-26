"""Host runtime bridge connecting the JAV VM to stdlib modules and local packages."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any, Callable

from bytecode.code_object import CodeObject
from bytecode.compiler import compile_file
from bytecode.serializer import load_jbc
from compiler.errors import JavImportError
from compiler.runtime import JavModule, JavNativeFunction
from standard_library import create_builtins, get_stdlib_module


class RuntimeBridge:
    """Provides host built-ins, standard library modules, and module resolution."""

    def __init__(
        self,
        *,
        output_fn: Callable[[str], None] = print,
        input_fn: Callable[[str], str] = input,
        search_paths: list[Path] | None = None,
        sandbox_root: Path | None = None,
    ) -> None:
        self.output_fn = output_fn
        self.input_fn = input_fn
        self.search_paths = list(search_paths or [])
        self.sandbox_root = (sandbox_root or Path.cwd()).resolve()
        self._builtin_names = set(create_builtins(self.input_fn).keys())

    def create_builtins(self) -> dict[str, JavNativeFunction]:
        return create_builtins(self.input_fn)

    def get_stdlib(self, name: str, *, scheduler: Any = None) -> JavModule | None:
        return get_stdlib_module(name, sandbox_root=self.sandbox_root, scheduler=scheduler)

    @property
    def builtin_names(self) -> set[str]:
        return set(self._builtin_names)

    def resolve_module_path(self, target: str, *, current_filename: str, is_path: bool, line: int, column: int) -> Path:
        candidates: list[Path] = []
        rel_jav = target if target.endswith(".jav") else f"{target}.jav"
        rel_jbc = target if target.endswith(".jbc") else f"{target}.jbc"

        if current_filename and current_filename != "<stdin>":
            cur_dir = Path(current_filename).resolve().parent
            candidates.extend([cur_dir / target, cur_dir / rel_jav, cur_dir / rel_jbc])

        for sp in self.search_paths:
            candidates.extend([sp / target, sp / rel_jav, sp / rel_jbc])

        cwd = Path.cwd()
        candidates.extend([cwd / target, cwd / rel_jav, cwd / rel_jbc])

        # Installed local packages in `jav_packages/<name>/`
        if not is_path:
            pkg_roots = [self.sandbox_root]
            if current_filename and current_filename != "<stdin>":
                pkg_roots.insert(0, Path(current_filename).resolve().parent)
            pkg_roots.append(cwd)
            for root in pkg_roots:
                pkg_dir = root / "jav_packages" / target
                if pkg_dir.is_dir():
                    entry_rel = "main.jav"
                    for manifest_name in ("jav_package.toml", "jav.toml"):
                        manifest_path = pkg_dir / manifest_name
                        if manifest_path.is_file():
                            try:
                                meta = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
                                section = meta.get("package") or meta.get("project") or {}
                                if isinstance(section.get("entry"), str):
                                    entry_rel = section["entry"]
                            except (OSError, tomllib.TOMLDecodeError):
                                pass
                            break
                    entry_path = (pkg_dir / entry_rel).resolve()
                    if entry_path.is_relative_to(pkg_dir.resolve()) and entry_path.is_file():
                        return entry_path

        for cand in candidates:
            if cand.is_file():
                return cand

        raise JavImportError(
            f"Cannot find module: '{target}'",
            filename=current_filename,
            line=line,
            column=column,
            suggestion="Check the module name or file path. Built-in modules: math, text, random, time, files, json, http.",
        )

    def load_module_code(self, file_path: Path, display_name: str, *, current_filename: str) -> CodeObject:
        if file_path.suffix == ".jbc":
            return load_jbc(file_path)
        try:
            return compile_file(file_path)
        except (OSError, UnicodeDecodeError) as err:
            raise JavImportError(
                f"Cannot read module '{display_name}': {err}",
                filename=current_filename,
                suggestion="Make sure the module file is readable and saved as UTF-8 text.",
            )
