"""Native module discovery, dependency graph, and circular-import checking."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from compiler.ast_nodes import ImportStmt, Program
from compiler.lexer import Lexer
from compiler.parser import Parser
from native.diagnostics import JavNativeCompileError
from native.stdlib import is_native_stdlib_module
from standard_library import STDLIB_FACTORIES


@dataclass
class NativeModuleUnit:
    """Parsed local JAV module participating in a native multi-file build."""

    alias: str
    logical_name: str
    path: Path
    program: Program
    imports: list[tuple[str, NativeModuleUnit]] = field(default_factory=list)
    stdlib_imports: list[tuple[str, str]] = field(default_factory=list)


def resolve_local_module(
    target: str,
    *,
    is_path: bool,
    from_file: Path,
    search_paths: list[Path] | None = None,
    line: int = 1,
    column: int = 1,
) -> Path:
    """Resolve a local `.jav` module or installed `jav_packages/<name>` entry safely."""
    if not is_path and target in STDLIB_FACTORIES:
        raise JavNativeCompileError(
            f"Unsupported feature for native compilation: stdlib module import '{target}'.",
            filename=str(from_file),
            line=line,
            column=column,
            suggestion="Use built-in native functions or run with '--engine interpreter' / '--engine vm'.",
        )

    candidates: list[Path] = []
    rel_name = target if target.endswith(".jav") else f"{target}.jav"
    base_dir = from_file.resolve().parent
    candidates.extend([base_dir / target, base_dir / rel_name])

    for sp in search_paths or []:
        candidates.extend([sp / target, sp / rel_name])

    cwd = Path.cwd()
    candidates.extend([cwd / target, cwd / rel_name])

    # Local installed package check (`jav_packages/<name>/`) — never runs install scripts
    if not is_path:
        for root in (base_dir, cwd):
            pkg_dir = root / "jav_packages" / target
            if pkg_dir.is_dir():
                entry_rel = "main.jav"
                for mname in ("jav_package.toml", "jav.toml"):
                    mp = pkg_dir / mname
                    if mp.is_file():
                        try:
                            meta = tomllib.loads(mp.read_text(encoding="utf-8"))
                            sec = meta.get("package") or meta.get("project") or {}
                            if isinstance(sec.get("entry"), str):
                                entry_rel = sec["entry"]
                        except (OSError, tomllib.TOMLDecodeError):
                            pass
                        break
                entry_path = (pkg_dir / entry_rel).resolve()
                if entry_path.is_relative_to(pkg_dir.resolve()) and entry_path.is_file():
                    return entry_path

    for cand in candidates:
        if cand.is_file():
            return cand.resolve()

    raise JavNativeCompileError(
        f"Cannot find native module '{target}'.",
        filename=str(from_file),
        line=line,
        column=column,
        suggestion="Check the module path relative to the importing file.",
    )


def load_module_graph(
    entry_path: Path,
    *,
    search_paths: list[Path] | None = None,
) -> tuple[NativeModuleUnit, list[NativeModuleUnit]]:
    """Build a topologically ordered list of local modules, rejecting circular imports."""
    cache: dict[str, NativeModuleUnit] = {}
    visiting: list[str] = []
    ordered: list[NativeModuleUnit] = []

    def _visit(file_path: Path, logical_name: str, alias: str) -> NativeModuleUnit:
        resolved = str(file_path.resolve())
        if resolved in cache:
            return cache[resolved]
        if resolved in visiting:
            cycle = " -> ".join(Path(p).name for p in visiting + [resolved])
            raise JavNativeCompileError(
                f"Circular import detected during native compilation: {cycle}.",
                filename=str(file_path),
                suggestion="Break the circular dependency by extracting shared functions into a third file.",
            )

        source = file_path.read_text(encoding="utf-8")
        tokens = Lexer(source, filename=str(file_path)).tokenize()
        program = Parser(tokens, filename=str(file_path), source_lines=source.splitlines()).parse()

        unit = NativeModuleUnit(
            alias=alias,
            logical_name=logical_name,
            path=file_path.resolve(),
            program=program,
        )
        visiting.append(resolved)
        try:
            for stmt in program.statements:
                if isinstance(stmt, ImportStmt):
                    if not stmt.is_path and is_native_stdlib_module(stmt.target):
                        alias = stmt.alias or stmt.target
                        unit.stdlib_imports.append((alias, stmt.target))
                        continue
                    dep_path = resolve_local_module(
                        stmt.target,
                        is_path=stmt.is_path,
                        from_file=file_path,
                        search_paths=search_paths,
                        line=stmt.line,
                        column=stmt.column,
                    )
                    dep_alias = stmt.alias or (dep_path.stem if stmt.is_path else stmt.target)
                    dep_unit = _visit(dep_path, dep_path.stem, dep_alias)
                    unit.imports.append((dep_alias, dep_unit))
        finally:
            visiting.pop()

        cache[resolved] = unit
        ordered.append(unit)
        return unit

    entry_unit = _visit(entry_path.resolve(), entry_path.stem, entry_path.stem)
    return entry_unit, ordered
