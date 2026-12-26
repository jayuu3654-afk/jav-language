"""High-level native executable build & inspection orchestration."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from compiler import __version__
from native.backend import select_backend
from native.diagnostics import JavNativeCompileError
from native.ir import IRModule, optimize_ir_module, verify_ir_module
from native.linker import ensure_native_runtime, link_executable
from native.lowering import lower_module_graph, lower_source_to_ir
from native.modules import load_module_graph
from native.ownership import insert_arc_in_module, verify_ownership
from native.target import TargetTriple, detect_host_target

JAV_NATIVE_ABI_VERSION = 4


@dataclass(frozen=True)
class NativeBuildResult:
    """Metadata produced after successfully compiling a native executable."""

    executable_path: Path
    metadata_path: Path
    target_triple: str
    opt_level: int
    debug: bool
    compile_time_ms: float
    size_bytes: int
    function_count: int
    ir_instruction_count: int
    abi_version: int = JAV_NATIVE_ABI_VERSION
    regalloc: bool = True
    modules: tuple[str, ...] = ()
    regalloc_stats: dict[str, int] | None = None


def _metadata_path(exe_path: Path) -> Path:
    return exe_path.parent / f"{exe_path.name}.javbuild.json"


def compile_source_to_ir(
    source: str,
    *,
    filename: str = "<stdin>",
    module_name: str = "main",
    opt_level: int = 1,
    with_arc: bool = True,
) -> IRModule:
    """Lower, verify, optimize, insert ARC, and verify ownership for JAV source."""
    ir_mod = lower_source_to_ir(source, filename=filename, module_name=module_name)
    verify_ir_module(ir_mod)
    if opt_level > 0:
        optimize_ir_module(ir_mod, level=opt_level)
        verify_ir_module(ir_mod)
    if with_arc:
        insert_arc_in_module(ir_mod)
        verify_ir_module(ir_mod)
        verify_ownership(ir_mod)
    return ir_mod


def compile_to_native(
    source_path: Path,
    *,
    output_path: Path | None = None,
    opt_level: int = 1,
    debug: bool = False,
    use_regalloc: bool = True,
    sanitize_address: bool = False,
    emit_asm_only: bool = False,
    target: TargetTriple | None = None,
    search_paths: list[Path] | None = None,
) -> NativeBuildResult:
    """Compile a `.jav` source file (and local module deps) into a native executable or `.s` asm."""
    t_start = time.perf_counter()
    resolved_src = source_path.resolve()
    if not resolved_src.is_file():
        raise JavNativeCompileError(
            f"Source file not found: '{source_path}'.",
            filename=str(source_path),
        )

    tgt = target or detect_host_target()
    backend = select_backend(tgt)
    if backend is None:
        raise JavNativeCompileError(
            f"Unsupported native target: '{tgt.triple}'.",
            filename=str(source_path),
            suggestion="Supported targets in v0.9.0: x86_64-linux-sysv, aarch64-linux-aapcs64.",
        )

    default_out = source_path.with_suffix(".s") if emit_asm_only else source_path.with_suffix("")
    out_exe = (output_path or default_out).resolve()
    if out_exe.exists() and out_exe.is_dir():
        raise JavNativeCompileError(
            f"Output path '{out_exe}' is a directory.",
            filename=str(source_path),
            suggestion="Specify a file path for the output with --output.",
        )
    out_exe.parent.mkdir(parents=True, exist_ok=True)

    entry_unit, ordered_units = load_module_graph(resolved_src, search_paths=search_paths)
    ir_mod = lower_module_graph(entry_unit, ordered_units)
    verify_ir_module(ir_mod)
    if opt_level > 0:
        optimize_ir_module(ir_mod, level=opt_level)
        verify_ir_module(ir_mod)
    insert_arc_in_module(ir_mod)
    verify_ir_module(ir_mod)
    verify_ownership(ir_mod)

    asm_source = backend.emit_assembly(ir_mod, debug=debug, use_regalloc=use_regalloc)
    if emit_asm_only:
        out_exe.write_text(asm_source, encoding="utf-8")
    else:
        with tempfile.TemporaryDirectory(prefix="jav_obj_") as tmp:
            obj_path = Path(tmp) / "module.o"
            backend.assemble(asm_source, obj_path, debug=debug)
            runtime_lib = ensure_native_runtime(debug=debug, sanitize_address=sanitize_address)
            link_executable(
                obj_path,
                out_exe,
                runtime_lib=runtime_lib,
                debug=debug,
                sanitize_address=sanitize_address,
            )

    elapsed_ms = (time.perf_counter() - t_start) * 1000.0
    size_bytes = out_exe.stat().st_size
    ir_count = sum(len(b.instructions) for f in ir_mod.functions for b in f.blocks)
    module_names = tuple(u.logical_name for u in ordered_units)
    regalloc_stats = dict(getattr(backend, "last_regalloc_stats", {}))

    meta: dict[str, Any] = {
        "compiler": "JAV Native Compiler",
        "compiler_version": __version__,
        "abi_version": JAV_NATIVE_ABI_VERSION,
        "source_file": str(source_path),
        "executable": str(out_exe),
        "target_triple": tgt.triple,
        "object_format": tgt.object_format,
        "backend": type(backend).__name__,
        "optimization_level": f"O{opt_level}",
        "debug": debug,
        "build_mode": "debug" if debug else "release",
        "arc_enabled": True,
        "regalloc_enabled": use_regalloc,
        "regalloc_stats": regalloc_stats,
        "sanitize_address": sanitize_address,
        "modules": list(module_names),
        "functions": len(ir_mod.functions),
        "ir_instructions": ir_count,
        "executable_bytes": size_bytes,
        "compile_time_ms": round(elapsed_ms, 2),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
    meta_file = _metadata_path(out_exe)
    meta_file.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    return NativeBuildResult(
        executable_path=out_exe,
        metadata_path=meta_file,
        target_triple=tgt.triple,
        opt_level=opt_level,
        debug=debug,
        compile_time_ms=elapsed_ms,
        size_bytes=size_bytes,
        function_count=len(ir_mod.functions),
        ir_instruction_count=ir_count,
        abi_version=JAV_NATIVE_ABI_VERSION,
        regalloc=use_regalloc,
        modules=module_names,
        regalloc_stats=regalloc_stats,
    )


def inspect_native_executable(exe_path: Path) -> str:
    """Inspect a native executable's file type, dynamic libs, and build metadata."""
    if not exe_path.is_file():
        raise JavNativeCompileError(f"Executable not found: '{exe_path}'.", filename=str(exe_path))

    lines = [
        f"Executable: {exe_path}",
        f"Size:       {exe_path.stat().st_size} bytes",
    ]

    meta_file = _metadata_path(exe_path.resolve())
    if meta_file.is_file():
        lines.append("\nBuild Metadata:")
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        for k, v in meta.items():
            lines.append(f"  {k:<20} {v}")

    file_bin = shutil.which("file")
    if file_bin:
        proc = subprocess.run([file_bin, str(exe_path)], capture_output=True, text=True, timeout=10)
        if proc.returncode == 0:
            lines.append(f"\nFile Type:\n  {proc.stdout.strip()}")

    ldd_bin = shutil.which("ldd")
    if ldd_bin:
        proc = subprocess.run([ldd_bin, str(exe_path)], capture_output=True, text=True, timeout=10)
        if proc.returncode == 0:
            lines.append("\nShared Library Dependencies:")
            for dep in proc.stdout.strip().splitlines():
                lines.append(f"  {dep.strip()}")

    return "\n".join(lines)
