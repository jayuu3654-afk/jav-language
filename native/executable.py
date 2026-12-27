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
from native.linker import (
    build_shared_library,
    build_static_library,
    ensure_native_runtime,
    link_executable,
)
from native.lowering import lower_module_graph, lower_source_to_ir
from native.modules import load_module_graph
from native.ownership import insert_arc_in_module, verify_ownership
from native.target import TargetTriple, detect_host_target

JAV_NATIVE_ABI_VERSION = 9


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
    sanitize_thread: bool = False,
    emit_asm_only: bool = False,
    target_kind: str = "executable",
    target: TargetTriple | None = None,
    search_paths: list[Path] | None = None,
    toolchain: str = "system",
    runtime_profile: str = "compatibility",
) -> NativeBuildResult:
    """Compile a `.jav` source file (and local module deps) into an executable, static lib, shared lib, or `.s` asm."""
    if toolchain not in ("system", "jav"):
        raise JavNativeCompileError(f"Unknown toolchain mode '{toolchain}'. Expected 'system' or 'jav'.")
    if runtime_profile not in ("compatibility", "native-core", "extended"):
        raise JavNativeCompileError(
            f"Unknown runtime profile '{runtime_profile}'. Expected 'compatibility', 'native-core', or 'extended'."
        )
    if runtime_profile == "native-core":
        toolchain = "jav"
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
            suggestion="Supported targets in v1.1.0: x86_64-linux-sysv (stable), aarch64-linux-aapcs64 (experimental/partial).",
        )

    if target_kind not in ("executable", "static-lib", "shared-lib"):
        raise JavNativeCompileError(f"Unknown native build target kind: '{target_kind}'.")

    is_lib = target_kind in ("static-lib", "shared-lib")
    use_pic = target_kind == "shared-lib"
    if emit_asm_only:
        default_out = source_path.with_suffix(".s")
    elif target_kind == "static-lib":
        default_out = source_path.with_name(f"lib{source_path.stem}.a")
    elif target_kind == "shared-lib":
        default_out = source_path.with_name(f"lib{source_path.stem}.so")
    else:
        default_out = source_path.with_suffix("")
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

    if type(backend).__name__ == "X86_64SysVBackend":
        asm_source = backend.emit_assembly(
            ir_mod,
            debug=debug,
            use_regalloc=use_regalloc,
            is_library=is_lib,
            pic=use_pic,
        )
    else:
        asm_source = backend.emit_assembly(ir_mod, debug=debug, use_regalloc=use_regalloc)
    used_jav_asm = False
    used_jav_linker = False
    freestanding = False
    external_tools: list[str] = []
    if emit_asm_only:
        out_exe.write_text(asm_source, encoding="utf-8")
    elif runtime_profile == "native-core" and target_kind == "executable":
        if type(backend).__name__ != "X86_64SysVBackend":
            raise JavNativeCompileError(
                "The 'native-core' freestanding runtime profile currently targets Linux x86-64 only."
            )
        import os as _os
        from native.runtime_core import build_core_archive
        from native.toolchain import assemble_x86_64, link_elf64_exec

        app_obj = assemble_x86_64(asm_source, filename=str(source_path))
        core_ar, _ = build_core_archive()
        exe_bytes = link_elf64_exec([app_obj], entry_symbol="_start", archives=[("libjav_core.a", core_ar)])
        out_exe.write_bytes(exe_bytes)
        _os.chmod(out_exe, 0o755)
        used_jav_asm = True
        used_jav_linker = True
        freestanding = True
    else:
        with tempfile.TemporaryDirectory(prefix="jav_obj_") as tmp:
            obj_path = Path(tmp) / "module.o"
            if toolchain == "jav" and type(backend).__name__ == "X86_64SysVBackend":
                from native.toolchain import assemble_x86_64, write_elf64_rel

                elf_obj = assemble_x86_64(asm_source, filename=str(source_path))
                obj_path.write_bytes(write_elf64_rel(elf_obj))
                used_jav_asm = True
            else:
                backend.assemble(asm_source, obj_path, debug=debug)
                external_tools.append("as")
            if target_kind == "static-lib":
                if toolchain == "jav":
                    from native.toolchain import write_archive

                    out_exe.write_bytes(write_archive([(f"{source_path.stem}.o", obj_path.read_bytes())]))
                else:
                    build_static_library(obj_path, out_exe)
                    external_tools.append("ar")
            elif target_kind == "shared-lib":
                runtime_lib = ensure_native_runtime(debug=debug, sanitize_address=sanitize_address, pic=True)
                build_shared_library(obj_path, out_exe, runtime_lib=runtime_lib, debug=debug)
                external_tools.extend(["gcc/cc (runtime)", "gcc/cc (shared link)"])
            else:
                runtime_lib = ensure_native_runtime(
                    debug=debug,
                    sanitize_address=sanitize_address,
                    sanitize_thread=sanitize_thread,
                )
                link_executable(
                    obj_path,
                    out_exe,
                    runtime_lib=runtime_lib,
                    debug=debug,
                    sanitize_address=sanitize_address,
                    sanitize_thread=sanitize_thread,
                )
                external_tools.extend(["gcc/cc (runtime)", "gcc/cc (dynamic link)"])

    elapsed_ms = (time.perf_counter() - t_start) * 1000.0
    size_bytes = out_exe.stat().st_size
    ir_count = sum(len(b.instructions) for f in ir_mod.functions for b in f.blocks)
    module_names = tuple(u.logical_name for u in ordered_units)
    regalloc_stats = dict(getattr(backend, "last_regalloc_stats", {}))
    exported_syms = [f"jav_fn_{f.name}" for f in ir_mod.functions if not f.is_entry and not f.name.startswith("__")]
    if is_lib:
        exported_syms.append("jav_lib_abi_version")

    debug_info = list(getattr(backend, "last_debug_info", []))
    debug_info_file: Path | None = None
    if debug and debug_info:
        debug_info_file = out_exe.parent / f"{out_exe.name}.javdebug.json"
        debug_info_file.write_text(json.dumps({"abi_version": JAV_NATIVE_ABI_VERSION, "functions": debug_info}, indent=2) + "\n", encoding="utf-8")

    meta: dict[str, Any] = {
        "compiler": "JAV Native Compiler",
        "compiler_version": __version__,
        "abi_version": JAV_NATIVE_ABI_VERSION,
        "target_kind": target_kind,
        "source_file": str(source_path),
        "executable": str(out_exe),
        "target_triple": tgt.triple,
        "target_architecture": tgt.arch,
        "object_format": tgt.object_format,
        "backend": type(backend).__name__,
        "toolchain_mode": toolchain,
        "runtime_profile": runtime_profile,
        "runtime_abi": JAV_NATIVE_ABI_VERSION,
        "runtime_implementation": "jav-core-x86_64-asm" if freestanding else "libjav_rt.a (C11)",
        "assembler": "jav-x86_64-assembler" if used_jav_asm else "gnu-as",
        "object_writer": "jav-elf64-writer" if used_jav_asm else "gnu-as",
        "archive_writer": "jav-ar-writer" if (freestanding or (toolchain == "jav" and target_kind == "static-lib")) else "gnu-ar",
        "linker": "jav-elf64-linker" if used_jav_linker else ("system-cc-driver (dynamic libc/libjav_rt.a)" if target_kind in ("executable", "shared-lib") else "none"),
        "runtime_compiler": "jav-x86_64-assembler (none — freestanding)" if freestanding else ("gcc/cc (transitional)" if target_kind in ("executable", "shared-lib") else "none"),
        "link_mode": "static-freestanding" if freestanding else ("dynamic-libc" if target_kind in ("executable", "shared-lib") else "archive"),
        "external_dependencies": [] if freestanding else ["libc.so.6", "libm.so.6", "libpthread"],
        "uses_libc": not freestanding,
        "uses_gcc": not freestanding,
        "uses_gnu_as": not used_jav_asm,
        "uses_gnu_ld": not used_jav_linker,
        "freestanding": freestanding,
        "external_tools_used": external_tools,
        "toolchain_independent": freestanding,
        "optimization_level": f"O{opt_level}",
        "debug": debug,
        "build_mode": "debug" if debug else "release",
        "arc_enabled": True,
        "regalloc_enabled": use_regalloc,
        "regalloc_stats": regalloc_stats,
        "sanitize_address": sanitize_address,
        "modules": list(module_names),
        "exported_symbols": exported_syms,
        "globals": [g for g, _ in ir_mod.globals],
        "functions": len(ir_mod.functions),
        "ir_instructions": ir_count,
        "executable_bytes": size_bytes,
        "compile_time_ms": round(elapsed_ms, 2),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
    if debug_info_file is not None:
        meta["debug_info_file"] = str(debug_info_file)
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
