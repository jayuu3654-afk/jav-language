#!/usr/bin/env python3
"""Command-line interface and interactive REPL for the JAV programming language."""

from __future__ import annotations

import os
import pprint
import re
import sys
import traceback
from pathlib import Path

from analyzer import analyze_path
from bytecode import compile_file, disassemble, dump_jbc, load_jbc, verify_code_object
from compiler import JavError, __version__
from compiler.interpreter import Interpreter
from compiler.lexer import Lexer
from compiler.parser import Parser
from compiler.runtime import format_value
from formatter import format_file, format_path
from native import (
    SUPPORTED_TARGETS,
    TargetTriple,
    compile_source_to_ir,
    compile_to_native,
    detect_host_target,
    inspect_native_executable,
    probe_toolchain,
)
from native.ir import format_ir
from packages import PackageManager
from testing import run_tests
from vm import VirtualMachine

BANNER = f"""JAV Programming Language v{__version__}
Type JAV code to run it, 'help' for commands, or 'exit' to quit."""

HELP_TEXT = f"""JAV Programming Language v{__version__}

Usage:
  python jav.py                              Start the interactive REPL
  python jav.py run <file.jav>               Run a JAV program (interpreter default)
  python jav.py run <file.jav> --engine vm   Run using the JAV Bytecode VM
  python jav.py run <file.jav> --engine native
                                             Compile natively and run executable
  python jav.py build <file.jav> [-o <exe>] [--arch x86_64|arm64] [--emit-asm] [--debug]
                                             Build a standalone native executable (default: native)
  python jav.py run <file.jbc>               Verify and execute compiled bytecode
  python jav.py compile <file.jav> [--output <out.jbc>] [--optimize]
                                             Compile JAV source to .jbc bytecode
  python jav.py compile <file.jav> --target native [-O0|-O1|-O2] [--no-regalloc] [--debug] [--output <exe>]
                                             Compile JAV source to a standalone native executable
  python jav.py inspect-ir <file.jav> [-O0|-O1|-O2]
                                             Print verified JAV IR
  python jav.py inspect-native <exe>         Inspect native binary & build metadata
  python jav.py targets                      Show supported native targets & toolchain
  python jav.py disassemble <file.jbc|.jav>  Disassemble bytecode instructions
  python jav.py verify <file.jbc>            Verify a .jbc bytecode file
  python jav.py memory [--stats|--objects|--gc|--limits]
                                             Inspect logical JAV heap and GC
  python jav.py memory --native [--stats|--leaks|--gc|--gc-stats|--objects]
                                             Run native ARC & cycle GC diagnostics
  python jav.py check <file.jav>             Check syntax without running
  python jav.py tokens <file.jav>            Print tokens produced by the lexer
  python jav.py ast <file.jav>               Print the parsed AST
  python jav.py format <path>                Format file or project (stdout)
  python jav.py format <path> --check        Exit non-zero if formatting is needed
  python jav.py format <path> --write        Format file(s) in place
  python jav.py analyze <path> [--strict]    Run static analysis without executing
  python jav.py test [<path>] [--verbose]    Discover and run JAV test blocks
  python jav.py init [--force]               Create jav.toml project manifest
  python jav.py packages                     List installed packages (alias: list)
  python jav.py install [<pkg_or_path>]      Install local package(s)
  python jav.py remove <pkg>                 Remove a package (alias: uninstall)
  python jav.py update [<pkg>]               Update installed local package(s)
  python jav.py version                      Show version information
  python jav.py help [<command>]             Show general or command-specific help

Options:
  --debug                                    Show full Python traceback on errors
  --engine <interpreter|vm|native>           Select execution engine for `run`
  --target <bytecode|native>                 Select compilation target for `compile`
  --arch <x86_64|arm64>                      Target architecture for `build` / `compile`
  --emit-asm                                 Write generated assembly (.s) instead of linking
  -O0 | -O1 | -O2                            Native optimization level (default: -O1)
  --no-regalloc                              Disable linear-scan register allocation
  --optimize                                 Enable constant folding & peephole optimizer
  --sandbox <dir>                            Restrict file I/O to a specific folder
  --registry <dir>                           Local registry folder for package commands
"""

_BLOCK_OPENERS = {"if", "repeat", "while", "for", "function", "try", "test"}


def _resolve_jav_path(file_path: str, *, allow_jbc: bool = False) -> str:
    """Resolve `.jav` / `.jbc` paths automatically, including a unique subfolder match.

    Examples (from any project folder):
      `jav run day78`      -> `day78.jav` (or `sub/day78.jav` if unique)
      `jav run check.jav`  -> `test_programs/check.jav` if unique in cwd
    """
    p = Path(file_path)
    if p.exists():
        return file_path
    if p.suffix == "":
        jav_cand = Path(f"{file_path}.jav")
        if jav_cand.exists():
            return str(jav_cand)
        if allow_jbc:
            jbc_cand = Path(f"{file_path}.jbc")
            if jbc_cand.exists():
                return str(jbc_cand)

    # Auto-search subfolders inside cwd only for bare filenames (no path separators)
    if not p.is_absolute() and len(p.parts) == 1 and file_path not in (".", ".."):
        target_names = [file_path] if p.suffix in (".jav", ".jbc") else [f"{file_path}.jav"]
        if allow_jbc and p.suffix == "":
            target_names.append(f"{file_path}.jbc")
        skip_dirs = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", "jav_packages"}
        cwd = Path.cwd().resolve()
        matches: list[Path] = []
        for root, dirs, files in os.walk(cwd):
            dirs[:] = sorted(d for d in dirs if d not in skip_dirs and not d.startswith("."))
            for fname in files:
                if fname in target_names:
                    matches.append(Path(root) / fname)
        if len(matches) == 1:
            return str(matches[0].relative_to(cwd))
        if len(matches) > 1:
            rels = ", ".join(str(m.relative_to(cwd)) for m in matches[:6])
            raise JavError(
                f"Multiple files match '{file_path}': {rels}",
                filename=file_path,
                suggestion=f"Run with the folder path, e.g.: jav run {matches[0].relative_to(cwd)}",
            )

    return file_path


def _read_source_file(file_path: str) -> tuple[Path, str]:
    file_path = _resolve_jav_path(file_path)
    path = Path(file_path)
    if not path.exists():
        raise JavError(
            f"File not found: {file_path}",
            filename=file_path,
            suggestion="Check the file path and make sure the file exists.",
        )
    if not path.is_file():
        raise JavError(
            f"Path is not a file: {file_path}",
            filename=file_path,
            suggestion="Provide a path to a .jav source file.",
        )
    try:
        return path, path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        raise JavError(
            f"Could not read file '{file_path}': {err}",
            filename=file_path,
            suggestion="Check file permissions and make sure the file is saved as UTF-8 text.",
        )


def _print_error(err: Exception, *, debug: bool) -> None:
    if isinstance(err, JavError):
        print(err.format_user_message(), file=sys.stderr)
    else:
        print(f"Internal error: {err}", file=sys.stderr)
    if debug:
        print("\n--- Debug Traceback ---", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)


def _extract_flag_value(args: list[str], flag: str) -> tuple[str | None, list[str]]:
    if flag not in args:
        return None, args
    idx = args.index(flag)
    if idx + 1 >= len(args):
        raise JavError(
            f"Missing value after '{flag}'.",
            filename="<cli>",
            suggestion=f"Provide a value after {flag}.",
        )
    value = args[idx + 1]
    remaining = args[:idx] + args[idx + 2 :]
    return value, remaining


def run_file(
    file_path: str,
    *,
    debug: bool = False,
    sandbox_dir: str | None = None,
    engine: str = "interpreter",
    optimize: bool = False,
    opt_level: int = 1,
    use_regalloc: bool = True,
) -> int:
    """Execute a `.jav` source file (interpreter or VM) or `.jbc` bytecode file."""
    try:
        file_path = _resolve_jav_path(file_path, allow_jbc=True)
        path = Path(file_path)
        if not path.exists():
            raise JavError(
                f"File not found: {file_path}",
                filename=file_path,
                suggestion="Check the file path and make sure the file exists.",
            )
        if not path.is_file():
            raise JavError(
                f"Path is not a file: {file_path}",
                filename=file_path,
                suggestion="Provide a path to a .jav or .jbc file.",
            )

        resolved_script = path.resolve()
        if sandbox_dir is not None:
            sandbox_root = Path(sandbox_dir).resolve()
        else:
            cwd = Path.cwd().resolve()
            sandbox_root = cwd if resolved_script.is_relative_to(cwd) else resolved_script.parent

        # Direct `.jbc` bytecode execution always verifies and runs on the VM
        if path.suffix == ".jbc":
            code = load_jbc(path)
            vm = VirtualMachine(search_paths=[resolved_script.parent], sandbox_root=sandbox_root)
            vm.execute(code)
            return 0

        if engine not in ("interpreter", "vm", "native"):
            raise JavError(
                f"Unknown execution engine: '{engine}'.",
                filename="<cli>",
                suggestion="Choose '--engine interpreter', '--engine vm', or '--engine native'.",
            )

        if engine == "native":
            import subprocess as _sp
            import tempfile as _tf

            with _tf.TemporaryDirectory(prefix="jav_run_native_") as tmp:
                exe_path = Path(tmp) / path.stem
                res = compile_to_native(
                    path,
                    output_path=exe_path,
                    opt_level=opt_level,
                    debug=debug,
                    use_regalloc=use_regalloc,
                )
                proc = _sp.run([str(res.executable_path)])
                return proc.returncode

        _, source = _read_source_file(file_path)
        if engine == "vm":
            vm = VirtualMachine(search_paths=[resolved_script.parent], sandbox_root=sandbox_root)
            vm.run_source(source, filename=str(path), optimize=optimize)
            return 0

        interpreter = Interpreter(
            search_paths=[resolved_script.parent],
            sandbox_root=sandbox_root,
        )
        interpreter.run_source(source, filename=str(path))
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1
    except KeyboardInterrupt:
        print("\nProgram interrupted.", file=sys.stderr)
        return 130
    except Exception as err:
        _print_error(err, debug=debug)
        return 1


def cmd_compile(
    args: list[str],
    *,
    debug: bool = False,
    optimize: bool = False,
    opt_level: int = 1,
    use_regalloc: bool = True,
    emit_asm_only: bool = False,
) -> int:
    """Handle `jav compile` / `jav build` with `--target`, `--arch`, `--emit-asm`, `--debug`."""
    try:
        target_arg, rest = _extract_flag_value(args, "--target")
        arch_arg, rest = _extract_flag_value(rest, "--arch")
        toolchain_arg, rest = _extract_flag_value(rest, "--toolchain")
        toolchain_mode = (toolchain_arg or "system").lower()
        rt_prof_arg, rest = _extract_flag_value(rest, "--runtime-profile")
        rt_profile = (rt_prof_arg or "compatibility").lower()
        output_arg, rest = _extract_flag_value(rest, "--output")
        if output_arg is None:
            output_arg, rest = _extract_flag_value(rest, "-o")
        target = (target_arg or "bytecode").lower()
        if not rest:
            print(
                "Error: Missing source file path for 'compile'.\n\nSuggestion: Run like: jav build examples/hello.jav",
                file=sys.stderr,
            )
            return 1
        src_path, _ = _read_source_file(rest[0])

        if target in ("native", "static-lib", "shared-lib"):
            tgt = None
            if arch_arg:
                arch_low = arch_arg.lower()
                if arch_low in ("x86_64", "amd64"):
                    tgt = TargetTriple(arch="x86_64", os_name="linux", abi="sysv", object_format="elf64")
                elif arch_low in ("arm64", "aarch64"):
                    tgt = TargetTriple(arch="aarch64", os_name="linux", abi="aapcs64", object_format="elf64")
                else:
                    raise JavError(
                        f"Unknown target architecture: '{arch_arg}'.",
                        filename="<cli>",
                        suggestion="Use '--arch x86_64' or '--arch arm64'.",
                    )
            out_path = Path(output_arg) if output_arg else None
            t_kind = "executable" if target == "native" else target
            build = compile_to_native(
                src_path,
                output_path=out_path,
                opt_level=0 if (debug and opt_level == 1) else opt_level,
                debug=debug,
                use_regalloc=use_regalloc,
                emit_asm_only=emit_asm_only,
                target_kind=t_kind,
                target=tgt,
                toolchain=toolchain_mode,
                runtime_profile=rt_profile,
            )
            kind_lbl = "assembly" if emit_asm_only else ("native executable" if t_kind == "executable" else t_kind)
            print(
                f"Compiled {kind_lbl}: {build.executable_path}\n"
                f"  target:    {build.target_triple}\n"
                f"  mode:      {'debug' if build.debug else 'release'} (-O{build.opt_level})\n"
                f"  abi:       v{build.abi_version}\n"
                f"  regalloc:  {'enabled' if build.regalloc else 'disabled'}\n"
                f"  modules:   {', '.join(build.modules)}\n"
                f"  size:      {build.size_bytes} bytes\n"
                f"  time:      {build.compile_time_ms:.2f} ms\n"
                f"  metadata:  {build.metadata_path}"
            )
            return 0

        if target != "bytecode":
            raise JavError(
                f"Unknown compile target: '{target}'.",
                filename="<cli>",
                suggestion="Use '--target bytecode' or '--target native'.",
            )

        out_path = Path(output_arg) if output_arg else src_path.with_suffix(".jbc")
        code = compile_file(src_path, optimize=optimize)
        dump_jbc(code, out_path)
        opt_note = " (optimized)" if optimize else ""
        print(f"Compiled {src_path} -> {out_path} ({len(code.instructions)} instructions{opt_note})")
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1


def cmd_inspect_ir(args: list[str], *, opt_level: int = 1, debug: bool = False) -> int:
    """Handle `jav inspect-ir <file.jav> [-O0|-O1|-O2]`."""
    if not args:
        print("Error: Missing source file path for 'inspect-ir'.", file=sys.stderr)
        return 1
    try:
        src_path, source = _read_source_file(args[0])
        ir_mod = compile_source_to_ir(source, filename=str(src_path), module_name=src_path.stem, opt_level=opt_level)
        print(format_ir(ir_mod))
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1


def cmd_inspect_native(args: list[str], *, debug: bool = False) -> int:
    """Handle `jav inspect-native <executable> [--debug-info]`."""
    show_dbg = "--debug-info" in args
    pos = [a for a in args if a != "--debug-info"]
    if not pos:
        print("Error: Missing executable path for 'inspect-native'.", file=sys.stderr)
        return 1
    try:
        exe_p = Path(pos[0])
        print(inspect_native_executable(exe_p))
        if show_dbg:
            dbg_file = exe_p.resolve().parent / f"{exe_p.name}.javdebug.json"
            if dbg_file.is_file():
                print(f"\nDebug Info ({dbg_file.name}):")
                print(dbg_file.read_text(encoding="utf-8").strip())
            else:
                print("\nDebug Info: not found (build with --debug to generate .javdebug.json).")
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1


def cmd_targets() -> int:
    """Handle `jav targets`."""
    host = detect_host_target()
    tools = probe_toolchain()
    print(f"Host target: {host.triple} ({'supported' if host.is_supported else 'unsupported'}, {host.object_format})")
    print("\nSupported native targets:")
    for t in SUPPORTED_TARGETS:
        print(f"  {t.triple:<24} ({t.object_format})")
    print("\nDetected native toolchain:")
    for name in ("as", "gcc", "cc", "ar", "ld", "file", "ldd", "readelf", "objdump", "clang", "llc"):
        status = tools[name] or "not found"
        print(f"  {name:<10} {status}")
    return 0


_COMMAND_HELP: dict[str, str] = {
    "run": (
        "Usage: jav run <file.jav> [--engine interpreter|vm|native] [-O0|-O1|-O2] [--no-regalloc]\n"
        "Run a JAV program or verified .jbc bytecode file.\n"
        "Examples:\n"
        "  jav run hello.jav\n"
        "  jav run hello.jav --engine native -O2\n"
        "  jav run hello.jav --engine vm --optimize"
    ),
    "build": (
        "Usage: jav build <file.jav> [-o <output>] [--arch x86_64|arm64] [--emit-asm] [-O0|-O1|-O2] [--no-regalloc] [--debug]\n"
        "Build a standalone native ELF64 executable (default target: native).\n"
        "Examples:\n"
        "  jav build hello.jav\n"
        "  jav build app.jav -o my_app -O2 --debug\n"
        "  jav build app.jav --runtime-profile native-core -o app_core\n"
        "  jav build app.jav --toolchain jav --runtime-profile native-core -o app_core\n"
        "  jav build app.jav --arch arm64 --emit-asm"
    ),
    "test": (
        "Usage: jav test [<file_or_dir>] [--engine interpreter|vm|native] [--verbose]\n"
        "Discover and run native JAV test blocks.\n"
        "Examples:\n"
        "  jav test\n"
        "  jav test myfile.jav --verbose\n"
        "  jav test myfile.jav --engine native"
    ),
    "async": (
        "Native cooperative async/await & nonblocking HTTP:\n"
        "  import http\n"
        "  import async\n"
        "  set t1 to http.get_async(\"https://example.com\")\n"
        "  set r1 to await t1\n"
        "Note: Cooperative single-threaded scheduling (not parallel OS threads)."
    ),
    "check": (
        "Usage: jav check <file.jav>\n"
        "Check JAV syntax without running the program.\n"
        "Example:\n"
        "  jav check app.jav"
    ),
    "format": (
        "Usage: jav format <file_or_dir> [--check | --write]\n"
        "Format JAV code consistently while preserving comments.\n"
        "Examples:\n"
        "  jav format app.jav\n"
        "  jav format app.jav --write"
    ),
    "memory": (
        "Usage:\n"
        "  jav memory [--stats|--objects|--gc|--limits]\n"
        "  jav memory --native [--stats|--leaks|--gc|--gc-stats|--objects]\n"
        "  jav runtime memory\n"
        "Inspect Python-hosted logical heap, compatibility native ABI v9 ARC + cycle GC,\n"
        "or freestanding native-core allocator statistics globals."
    ),
    "runtime": (
        "Usage: jav runtime <info | check | doctor | memory | verify | gc [stats | collect]>\n"
        "Inspect and verify JAV runtime profiles (Linux ABI v9; Android ABI v5).\n"
        "Profiles:\n"
        "  native-core     Freestanding Linux x86-64 (ZERO gcc/as/ld/libc; trial-deletion cycle GC; single-threaded)\n"
        "  compatibility   Full C11 libjav_rt.a (dicts, cycle GC, exceptions, net, GUI)\n"
        "  extended        Reserved for explicitly declared external system libraries\n"
        "Examples:\n"
        "  jav runtime info\n"
        "  jav runtime doctor\n"
        "  jav runtime memory\n"
        "  jav runtime gc stats\n"
        "  jav runtime gc collect\n"
        "  jav runtime verify"
    ),
    "gc": (
        "Usage: jav runtime gc [stats | collect]\n"
        "Inspect or run the freestanding native-core trial-deletion cycle collector.\n"
        "  jav runtime gc          Show cycle collector overview & policy\n"
        "  jav runtime gc stats    Run a self-contained cycle GC demo & report live stats\n"
        "  jav runtime gc collect  Compile & run a cyclic list graph test, showing reclamation\n"
        "Note: Single-threaded native-core runtime (Linux ABI v9; ZERO gcc/as/ld/libc)."
    ),
    "packages": (
        "Usage: jav packages (alias: jav list)\n"
        "List local packages installed in jav_packages/ and tracked in jav.lock.json."
    ),
    "install": (
        "Usage: jav install [<pkg_or_path>]\n"
        "Install local package(s) from a folder path or configured local registry (never runs scripts)."
    ),
    "remove": (
        "Usage: jav remove <pkg> (alias: jav uninstall <pkg>)\n"
        "Remove an installed package from jav_packages/, jav.toml, and jav.lock.json."
    ),
    "thread": (
        "Native OS threading (`import thread`, POSIX pthreads, ABI v9):\n"
        "  set h to thread.spawn(worker)\n"
        "  thread.join(h)\n"
        "  set m to thread.mutex()      # OS mutex (distinct from cooperative async mutex)\n"
        "  set s to thread.semaphore(2) # OS counting semaphore\n"
        "  set ch to thread.channel()   # Cross-thread Sendable-only FIFO channel\n"
        "Note: Only Sendable values (primitives, text, thread sync handles, atomic_i64) cross OS threads."
    ),
    "net": (
        "Native POSIX networking, OpenSSL 3 TLS & Linux epoll async (`import net`, ABI v8):\n"
        "  set srv to net.tcp_server(\"127.0.0.1\", 8080)\n"
        "  set c to srv.accept()\n"
        "  c.send(\"hello\") / c.receive(4096) / c.close()\n"
        "  set tls to net.tls_connect(\"example.com\", 443)\n"
        "  set u to net.udp_socket(\"127.0.0.1\", 0)\n"
        "  set t to net.async_connect(\"127.0.0.1\", 8080)  # epoll-backed nonblocking task"
    ),
    "websocket": (
        "RFC 6455 WebSocket client & server upgrade (`import websocket`, ABI v8):\n"
        "  set ws to websocket.connect(\"ws://127.0.0.1:8080/chat\")\n"
        "  ws.send_text(\"hi\") / ws.send_binary(data) / ws.ping(\"ok\")\n"
        "  set msg to ws.receive()   # {\"type\", \"data\", \"code\"}\n"
        "  ws.close(1000)\n"
        "Server side: set ws to websocket.accept(client_socket)"
    ),
    "database": (
        "Database abstraction & SQLite3 driver (`import database`, `import sqlite`, ABI v8):\n"
        "  set db to sqlite.open(\"app.db\")   # or \":memory:\"\n"
        "  db.execute(\"CREATE TABLE t (id INTEGER, name TEXT)\")\n"
        "  set st to db.prepare(\"INSERT INTO t VALUES (?, ?)\")\n"
        "  st.bind_i64(1, 1); st.bind_text(2, \"Javed\"); st.execute(); st.finalize()\n"
        "  set rows to db.query(\"SELECT * FROM t\")\n"
        "  db.begin() / db.commit() / db.rollback() / db.close()\n"
        "Note: SQLite loads libsqlite3.so.0 via dlopen. PostgreSQL (`import postgres`) is an interface stub."
    ),
    "ipc": (
        "Native IPC (`import ipc`, ABI v8):\n"
        "  set srv to ipc.unix_server(\"/tmp/app.sock\")   # chmod 0600, auto-unlink on close\n"
        "  set c to ipc.unix_connect(\"/tmp/app.sock\")\n"
        "  set p to ipc.pipe()                           # p.write(txt) / p.read(n) / p.close()\n"
        "  set shm to ipc.shm_create(\"/jav_mem\", 4096)   # bounds-checked 0600 POSIX shared memory\n"
        "  shm.write_i64(0, 42) / shm.read_i64(0) / shm.close() / ipc.shm_unlink(\"/jav_mem\")"
    ),
    "atomic": (
        "Native seq_cst atomic 64-bit integer (`import atomic`, Sendable, ABI v8):\n"
        "  set c to atomic.i64(0)\n"
        "  c.add(1) / c.sub(1) / c.load() / c.store(10)\n"
        "  c.exchange(5) / c.compare_exchange(5, 9)\n"
        "Safe to share directly across OS threads spawned via thread.spawn."
    ),
    "gui": (
        "Native Desktop GUI Framework (`import gui`, Qt 6.8.2 backend, ABI v9):\n"
        "  jav gui info              Show GUI backend, Qt version, display & plugins\n"
        "  jav gui check             Verify native GUI backend compiles & loads\n"
        "  jav gui package <app.jav> Build native executable + Linux Desktop App Bundle\n"
        "Example:\n"
        "  jav run examples/gui/hello_world.jav --engine native\n"
        "  jav build examples/gui/desktop_app.jav -o my_app\n"
        "  jav gui package examples/gui/desktop_app.jav --name MyApp"
    ),
    "android": (
        "Native Android Application Framework (JAV v1.5.0):\n"
        "  jav init MyApp --platform android   Create Android project scaffold\n"
        "  jav android info                    Show SDK, NDK, JDK, Gradle & ADB info\n"
        "  jav android check                   Verify APK build readiness\n"
        "  jav android doctor                  Full diagnostic report + missing items\n"
        "  jav android build <dir> [--release] Build & sign Android APK\n"
        "  jav android package <dir>           Alias for build\n"
        "  jav android inspect <app.apk>       Inspect APK contents, ABIs & signature\n"
        "  jav android devices                 List connected ADB devices\n"
        "  jav android install <dir>           Install APK via ADB\n"
        "  jav android run <dir>               Launch app via ADB\n"
        "  jav android logs [--lines N]        Read device logcat\n"
        "  jav android clean <dir>             Remove build/android/ artifacts\n"
        "Note: Native arm64-v8a libjav_app.so requires Android NDK (never auto-downloaded)."
    ),
}


def cmd_help(args: list[str]) -> int:
    """Handle `jav help` and `jav help <command>`."""
    if not args:
        print(HELP_TEXT.rstrip())
        return 0
    topic = args[0].lower()
    if topic in _COMMAND_HELP:
        print(_COMMAND_HELP[topic])
        return 0
    print(f"No detailed help found for '{topic}'. Showing general help:\n", file=sys.stderr)
    print(HELP_TEXT.rstrip())
    return 1


def cmd_memory(args: list[str]) -> int:
    """Handle `jav memory [--stats|--objects|--gc|--limits]` and `--native [--stats|--leaks|--gc|--gc-stats|--objects]`."""
    if "--native" in args:
        import os as _os
        import subprocess as _sp
        import tempfile as _tf

        show_stats = "--stats" in args or not any(f in args for f in ("--leaks", "--objects", "--gc", "--gc-stats"))
        show_leaks = "--leaks" in args
        show_gc = "--gc" in args or "--gc-stats" in args
        show_objects = "--objects" in args
        diag_source = (
            'set msg to "jav" + "-native"\n'
            'set items to [1, 2, 3]\n'
            'append with items, 4\n'
            'set user to {"name": "Javed", "score": 42}\n'
            'set cyc to []\n'
            'append with cyc, cyc\n'
            'set i to 0\n'
            'while i < 50\n'
            '    set tmp to "iter-" + to_text(i)\n'
            '    set i to i + 1\n'
            'end\n'
            'show length(items), user.name\n'
        )
        with _tf.TemporaryDirectory(prefix="jav_mem_diag_") as tmp:
            src_path = Path(tmp) / "memory_diag.jav"
            exe_path = Path(tmp) / "memory_diag"
            src_path.write_text(diag_source, encoding="utf-8")
            build = compile_to_native(src_path, output_path=exe_path, opt_level=1)
            env = dict(_os.environ)
            if show_stats or show_objects:
                env["JAV_RT_REPORT_STATS"] = "1"
            if show_leaks:
                env["JAV_RT_REPORT_LEAKS"] = "1"
            if show_gc:
                env["JAV_RT_REPORT_GC_STATS"] = "1"
            proc = _sp.run([str(build.executable_path)], capture_output=True, text=True, env=env, timeout=15)
            print(f"JAV Native Runtime Memory Diagnostic (ABI v{build.abi_version}):")
            print("  NOTE: Distinct from Python logical heap and static .rodata literals.")
            print(f"  Executable: {build.executable_path.name} ({build.size_bytes} bytes)")
            print(f"  Exit code:  {proc.returncode}")
            if proc.stderr.strip():
                print(proc.stderr.strip())
            if show_objects:
                print("  Tracked native object categories: JavStr (dynamic), JavList, JavDict, JavClosure, JavCell")
                print("  Untracked static literals live in .rodata (JAV_IMMORTAL_REF).")
            if show_leaks and "live=0" not in proc.stderr and "Live objects:      0 " not in proc.stderr:
                print("  WARNING: Native runtime reported live allocations at shutdown!")
            return proc.returncode

    vm = VirtualMachine()
    show_stats = "--stats" in args or not args
    show_objects = "--objects" in args
    run_gc = "--gc" in args
    show_limits = "--limits" in args

    if show_limits:
        limits = vm.heap.limits.as_dict()
        print("JAV Logical Heap Limits (excludes host Python process memory):")
        for k, v in limits.items():
            print(f"  {k:<22} {v}")

    if run_gc:
        vm.run_source(
            "set a to [1, 2, 3]\nset b to {self: a}\nappend with a, b\nset a to nothing\nset b to nothing\n",
            filename="<memory-check>",
        )
        before = vm.memory_stats()
        collected = vm.collect_garbage()
        after = vm.memory_stats()
        print(
            f"GC cycle complete: collected {collected} object(s) "
            f"(live: {before.live_objects} -> {after.live_objects}, "
            f"bytes: {before.live_bytes} -> {after.live_bytes}, "
            f"time: {vm.gc.last_duration_ms:.3f} ms)"
        )

    if show_objects:
        stats = vm.memory_stats()
        print("JAV Logical Heap Objects by Category:")
        if not stats.category_counts:
            print("  (no managed objects allocated)")
        else:
            for cat, count in sorted(stats.category_counts.items()):
                print(f"  {cat:<14} {count}")

    if show_stats:
        print(vm.memory_stats().format_report())
        print(f"  Host Python version: {sys.version.split()[0]} (process RSS not managed by JAV heap)")

    return 0


def cmd_disassemble(args: list[str], *, debug: bool = False) -> int:
    """Handle `jav disassemble <file.jbc | file.jav>`."""
    if not args:
        print("Error: Missing file path for 'disassemble'.", file=sys.stderr)
        return 1
    try:
        path = Path(args[0])
        if path.suffix == ".jbc":
            code = load_jbc(path)
        else:
            src_path, _ = _read_source_file(args[0])
            code = compile_file(src_path)
        print(disassemble(code))
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1


def cmd_verify(args: list[str], *, debug: bool = False) -> int:
    """Handle `jav verify <file.jbc>`."""
    if not args:
        print("Error: Missing bytecode file path for 'verify'.", file=sys.stderr)
        return 1
    try:
        path = Path(args[0])
        code = load_jbc(path)
        verify_code_object(code)
        print(f"OK: {path} is valid verified JAV bytecode ({len(code.instructions)} instructions).")
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1


def check_file(file_path: str, *, debug: bool = False) -> int:
    """Lex and parse a JAV file without executing it."""
    try:
        path, source = _read_source_file(file_path)
        tokens = Lexer(source, filename=str(path)).tokenize()
        Parser(tokens, filename=str(path), source_lines=source.splitlines()).parse()
        print(f"OK: {path} has valid JAV syntax.")
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1


def show_tokens(file_path: str, *, debug: bool = False) -> int:
    """Display the token stream produced by the lexer."""
    try:
        path, source = _read_source_file(file_path)
        tokens = Lexer(source, filename=str(path)).tokenize()
        for tok in tokens:
            print(tok)
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1


def show_ast(file_path: str, *, debug: bool = False) -> int:
    """Display the Abstract Syntax Tree produced by the parser."""
    try:
        path, source = _read_source_file(file_path)
        tokens = Lexer(source, filename=str(path)).tokenize()
        program = Parser(tokens, filename=str(path), source_lines=source.splitlines()).parse()
        pprint.pprint(program)
        return 0
    except JavError as err:
        _print_error(err, debug=debug)
        return 1


def cmd_format(args: list[str]) -> int:
    """Handle `jav format <path> [--check | --write]`."""
    check_only = "--check" in args
    write_in_place = "--write" in args
    positional = [a for a in args if a not in ("--check", "--write")]
    if not positional:
        print(
            "Error: Missing file or folder path for 'format'.\n\nSuggestion: Run like: python jav.py format examples/hello.jav",
            file=sys.stderr,
        )
        return 1

    target = Path(_resolve_jav_path(positional[0]))
    if not target.exists():
        print(f"Error: Path not found: {target}", file=sys.stderr)
        return 1

    if target.is_file() and not check_only and not write_in_place:
        res = format_file(target, write=False)
        sys.stdout.write(res.formatted)
        return 0

    results = format_path(target, write=write_in_place)
    if not results:
        print(f"No .jav files found in {target}.")
        return 0

    changed = [r for r in results if r.changed]
    if check_only:
        if changed:
            print("Files needing formatting:", file=sys.stderr)
            for item in changed:
                print(f"  {item.path}", file=sys.stderr)
            return 1
        print(f"OK: {len(results)} file(s) already formatted.")
        return 0

    if write_in_place:
        for item in changed:
            print(f"Formatted: {item.path}")
        print(f"Done: {len(changed)} updated, {len(results) - len(changed)} unchanged.")
        return 0

    # Printing multiple files to stdout when target is a directory
    for item in results:
        print(f"# --- {item.path} ---")
        sys.stdout.write(item.formatted)
    return 0


def cmd_analyze(args: list[str]) -> int:
    """Handle `jav analyze <path> [--strict]`."""
    strict = "--strict" in args
    positional = [a for a in args if a != "--strict"]
    if not positional:
        print(
            "Error: Missing file or folder path for 'analyze'.\n\nSuggestion: Run like: python jav.py analyze examples/hello.jav",
            file=sys.stderr,
        )
        return 1

    target = Path(_resolve_jav_path(positional[0]))
    if not target.exists():
        print(f"Error: Path not found: {target}", file=sys.stderr)
        return 1

    diagnostics = analyze_path(target)
    errors = [d for d in diagnostics if d.severity == "error"]
    warnings = [d for d in diagnostics if d.severity == "warning"]

    for diag in diagnostics:
        print(diag.format())

    if not diagnostics:
        print(f"OK: No issues found in {target}.")
        return 0

    print(f"\nSummary: {len(errors)} error(s), {len(warnings)} warning(s).")
    if errors or (strict and warnings):
        return 1
    return 0


def _run_native_tests(target: Path | None, *, verbose: bool = False) -> int:
    """Compile and execute each JAV `test` block in an isolated native process."""
    import subprocess as _sp
    import tempfile as _tf
    import time as _time

    root = (target or Path.cwd()).resolve()
    files = [root] if root.is_file() else sorted(root.rglob("*.jav"))
    passed = failed = 0
    t_all = _time.perf_counter()

    for fpath in files:
        if fpath.name.startswith("."):
            continue
        src = fpath.read_text(encoding="utf-8")
        lines = src.splitlines()
        tokens = Lexer(src, filename=str(fpath)).tokenize()
        prog = Parser(tokens, filename=str(fpath), source_lines=lines).parse()
        from compiler.ast_nodes import TestStmt

        test_blocks = [s for s in prog.statements if isinstance(s, TestStmt)]
        if not test_blocks:
            continue

        # Extract non-test source lines by replacing test headers/bodies carefully using AST line ranges
        # (preserve imports, helper functions, and constants cleanly)
        test_ranges: list[tuple[int, int]] = []
        for tb in test_blocks:
            end_line = tb.line
            for st in tb.body:
                end_line = max(end_line, st.line)
            # Find matching `end` line after last body statement
            search_i = end_line
            while search_i < len(lines) and lines[search_i].strip() != "end":
                search_i += 1
            test_ranges.append((tb.line, search_i + 1))

        kept_lines = list(lines)
        for s_ln, e_ln in test_ranges:
            for li in range(s_ln - 1, min(e_ln, len(kept_lines))):
                kept_lines[li] = ""
        preamble = "\n".join(kept_lines)

        for tb, (s_ln, e_ln) in zip(test_blocks, test_ranges):
            body_text = "\n".join(lines[s_ln : max(s_ln, e_ln - 1)])
            combined = preamble + "\n" + body_text + "\n"
            t0 = _time.perf_counter()
            with _tf.TemporaryDirectory(prefix="jav_ntest_") as tmp:
                t_src = Path(tmp) / fpath.name
                t_exe = Path(tmp) / "test_bin"
                t_src.write_text(combined, encoding="utf-8")
                try:
                    compile_to_native(t_src, output_path=t_exe, opt_level=0)
                    proc = _sp.run([str(t_exe)], cwd=str(fpath.parent), capture_output=True, text=True, timeout=20)
                except Exception as exc:
                    failed += 1
                    print(f"ERROR {fpath}:{tb.line}  {tb.name}\n      {exc}")
                    continue
                dur = (_time.perf_counter() - t0) * 1000.0
                if proc.returncode == 0:
                    passed += 1
                    if verbose:
                        print(f"PASS  {fpath}:{tb.line}  {tb.name} ({dur:.2f}ms)")
                else:
                    failed += 1
                    msg = proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else f"exit {proc.returncode}"
                    print(f"FAIL  {fpath}:{tb.line}  {tb.name}\n      {msg}")

    total = passed + failed
    if total == 0:
        print("No JAV test blocks found.")
        return 0
    elapsed = (_time.perf_counter() - t_all) * 1000.0
    print(f"\nNative Tests: {passed} passed, {failed} failed ({total} total in {elapsed:.2f}ms)")
    return 0 if failed == 0 else 1


def cmd_test(args: list[str], *, sandbox_dir: str | None = None, engine: str = "interpreter") -> int:
    """Handle `jav test [<path>] [--engine interpreter|native] [--verbose]`."""
    verbose = "--verbose" in args or "-v" in args
    positional = [a for a in args if a not in ("--verbose", "-v")]
    target = Path(_resolve_jav_path(positional[0])) if positional else None

    if target is not None and not target.exists():
        print(f"Error: Test path not found: {target}", file=sys.stderr)
        return 1

    if engine == "native":
        return _run_native_tests(target, verbose=verbose)

    sandbox_root = Path(sandbox_dir).resolve() if sandbox_dir else None
    suite = run_tests(target, sandbox_root=sandbox_root)

    if suite.total == 0 and not suite.file_errors:
        print("No JAV test blocks found.")
        return 0

    for fname, err_msg in suite.file_errors:
        print(f"ERROR in {fname}:\n{err_msg}", file=sys.stderr)

    for res in suite.results:
        if res.status == "passed":
            if verbose:
                print(f"PASS  {res.filename}:{res.line}  {res.name} ({res.duration_ms:.2f}ms)")
        elif res.status == "failed":
            loc = f"{res.filename}:{res.failure_line or res.line}"
            print(f"FAIL  {loc}  {res.name}\n      {res.message}")
        else:
            loc = f"{res.filename}:{res.failure_line or res.line}"
            print(f"ERROR {loc}  {res.name}\n      {res.message}")

    print(
        f"\nTests: {suite.passed} passed, {suite.failed} failed, {suite.errors} error(s) "
        f"({suite.total} total in {suite.duration_ms:.2f}ms)"
    )
    return 0 if suite.ok else 1


def _update_block_depth(line: str, current_depth: int) -> int:
    """Track open/close block depth so multi-line blocks work cleanly in the REPL."""
    stripped = line.lstrip()
    if not stripped or stripped.startswith("#") or stripped.startswith("//"):
        return current_depth

    match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\b", stripped)
    if not match:
        return current_depth
    first_word = match.group(1)
    if first_word in _BLOCK_OPENERS:
        return current_depth + 1
    if first_word == "end":
        return max(0, current_depth - 1)
    return current_depth


def start_repl(*, debug: bool = False) -> int:
    """Run the interactive JAV read-eval-print loop."""
    interpreter = Interpreter()
    print(BANNER)
    buffer: list[str] = []
    block_depth = 0

    while True:
        prompt = "jav> " if not buffer else "...> "
        try:
            line = input(prompt)
        except EOFError:
            print()
            return 0
        except KeyboardInterrupt:
            print("\n(cancelled)")
            buffer.clear()
            block_depth = 0
            continue

        stripped = line.strip()
        if not buffer:
            if stripped in ("exit", "quit"):
                return 0
            if stripped == "help":
                print(HELP_TEXT.rstrip())
                continue
            if stripped == "version":
                print(f"JAV v{__version__}")
                continue
            if stripped == "vars":
                user_vars = {
                    k: v
                    for k, v in interpreter.global_env.values.items()
                    if not repr(v).startswith("<builtin ")
                }
                if not user_vars:
                    print("(no variables defined yet)")
                else:
                    for name, val in sorted(user_vars.items()):
                        print(f"  {name} = {format_value(val, nested=True)}")
                continue
            if not stripped:
                continue

        buffer.append(line)
        block_depth = _update_block_depth(line, block_depth)
        if block_depth > 0:
            continue

        source = "\n".join(buffer)
        buffer.clear()
        try:
            result = interpreter.run_source(source, filename="<repl>", return_last=True)
            if result is not None:
                print(format_value(result, nested=True))
        except JavError as err:
            _print_error(err, debug=debug)
        except Exception as err:
            _print_error(err, debug=debug)


def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments and dispatch the requested command."""
    args = list(sys.argv[1:] if argv is None else argv)
    debug = False
    if "--debug" in args:
        debug = True
        args.remove("--debug")
    optimize = False
    if "--optimize" in args:
        optimize = True
        args.remove("--optimize")
    opt_level = 1
    for lvl_flag, lvl_val in (("-O0", 0), ("-O1", 1), ("-O2", 2)):
        if lvl_flag in args:
            opt_level = lvl_val
            args.remove(lvl_flag)
    use_regalloc = True
    if "--no-regalloc" in args:
        use_regalloc = False
        args.remove("--no-regalloc")
    emit_asm_only = False
    if "--emit-asm" in args:
        emit_asm_only = True
        args.remove("--emit-asm")

    try:
        sandbox_dir, args = _extract_flag_value(args, "--sandbox")
        registry_dir_str, args = _extract_flag_value(args, "--registry")
        engine_arg, args = _extract_flag_value(args, "--engine")
    except JavError as err:
        _print_error(err, debug=debug)
        return 1

    engine = engine_arg or "interpreter"
    registry_dir = Path(registry_dir_str) if registry_dir_str else None

    if not args:
        return start_repl(debug=debug)

    command = args[0]
    rest = args[1:]

    if command in ("version", "--version", "-v"):
        print(f"JAV Programming Language v{__version__}")
        return 0

    if command in ("help", "--help", "-h"):
        return cmd_help(rest)

    if command == "build":
        if not rest:
            print(
                "Error: Missing source file path for 'build'.\n\nSuggestion: Run like: jav build hello.jav",
                file=sys.stderr,
            )
            return 1
        build_args = list(rest)
        if "--target" not in build_args:
            build_args.extend(["--target", "native"])
        return cmd_compile(
            build_args,
            debug=debug,
            optimize=optimize,
            opt_level=opt_level,
            use_regalloc=use_regalloc,
            emit_asm_only=emit_asm_only,
        )

    if command == "gui":
        return cmd_gui(rest, debug=debug, opt_level=opt_level)

    if command == "android":
        return cmd_android(rest)

    if command == "toolchain":
        return cmd_toolchain(rest)

    if command == "runtime":
        return cmd_runtime(rest)

    if command == "assemble":
        return cmd_assemble(rest)

    if command == "link":
        return cmd_link(rest)

    if command == "repl":
        return start_repl(debug=debug)

    if command == "run":
        if not rest:
            print(
                "Error: Missing script path.\n\nSuggestion: Run like: python jav.py run examples/hello.jav",
                file=sys.stderr,
            )
            return 1
        return run_file(
            rest[0],
            debug=debug,
            sandbox_dir=sandbox_dir,
            engine=engine,
            optimize=optimize,
            opt_level=opt_level,
            use_regalloc=use_regalloc,
        )

    if command == "compile":
        return cmd_compile(
            rest,
            debug=debug,
            optimize=optimize,
            opt_level=opt_level,
            use_regalloc=use_regalloc,
            emit_asm_only=emit_asm_only,
        )

    if command == "inspect-ir":
        return cmd_inspect_ir(rest, opt_level=opt_level, debug=debug)

    if command == "inspect-native":
        return cmd_inspect_native(rest, debug=debug)

    if command == "targets":
        return cmd_targets()

    if command == "memory":
        return cmd_memory(rest)

    if command == "disassemble":
        return cmd_disassemble(rest, debug=debug)

    if command == "verify":
        return cmd_verify(rest, debug=debug)

    if command == "check":
        if not rest:
            print(
                "Error: Missing script path.\n\nSuggestion: Run like: python jav.py check examples/hello.jav",
                file=sys.stderr,
            )
            return 1
        return check_file(rest[0], debug=debug)

    if command == "tokens":
        if not rest:
            print("Error: Missing script path for 'tokens'.", file=sys.stderr)
            return 1
        return show_tokens(rest[0], debug=debug)

    if command == "ast":
        if not rest:
            print("Error: Missing script path for 'ast'.", file=sys.stderr)
            return 1
        return show_ast(rest[0], debug=debug)

    if command == "format":
        return cmd_format(rest)

    if command == "analyze":
        return cmd_analyze(rest)

    if command == "test":
        return cmd_test(rest, sandbox_dir=sandbox_dir, engine=engine)

    if command in ("init", "install", "uninstall", "remove", "list", "packages", "update"):
        try:
            pm = PackageManager(Path.cwd(), registry_dir=registry_dir)
            if command == "init":
                force = "--force" in rest
                clean_rest = [a for a in rest if a != "--force"]
                plat_val, clean_rest = _extract_flag_value(clean_rest, "--platform")
                name_val, clean_rest = _extract_flag_value(clean_rest, "--name")
                pkg_val, clean_rest = _extract_flag_value(clean_rest, "--package")
                if plat_val and plat_val.lower() == "android":
                    from android import init_android_project

                    target_dir = Path(clean_rest[0]) if clean_rest else Path(name_val or "MyAndroidApp")
                    manifest_path = init_android_project(
                        target_dir,
                        app_name=name_val,
                        package_id=pkg_val,
                        force=force,
                    )
                    print(f"Initialized JAV Android project: {target_dir} ({manifest_path})")
                    return 0
                if plat_val and plat_val.lower() not in ("desktop", "linux", "cli"):
                    print(f"Error: Unsupported platform '{plat_val}'. Supported: android, linux.", file=sys.stderr)
                    return 1
                manifest_path = pm.init_project(name=name_val, force=force)
                print(f"Initialized JAV project: {manifest_path}")
                return 0
            if command == "install":
                spec = rest[0] if rest else None
                installed = pm.install(spec)
                if not installed:
                    print("No dependencies to install.")
                else:
                    for pkg in installed:
                        print(
                            f"Installed {pkg.name} v{pkg.version}\n"
                            f"  source: {pkg.source_dir}\n"
                            f"  entry:  {pkg.entry}"
                        )
                return 0
            if command in ("uninstall", "remove"):
                if not rest:
                    print(f"Error: Missing package name for '{command}'.", file=sys.stderr)
                    return 1
                removed = pm.uninstall(rest[0])
                print(f"Removed {removed.name} v{removed.version}.")
                return 0
            if command in ("list", "packages"):
                packages = pm.list_installed()
                if not packages:
                    print("No packages installed.")
                else:
                    for pkg in packages:
                        print(f"  {pkg.name} v{pkg.version}  (entry: {pkg.entry}, source: {pkg.source})")
                return 0
            if command == "update":
                target_pkg = rest[0] if rest else None
                updated = pm.update(target_pkg)
                if not updated:
                    print("No installed packages to update.")
                else:
                    for pkg in updated:
                        print(f"Updated {pkg.name} v{pkg.version} from {pkg.source_dir}")
                return 0
        except JavError as err:
            _print_error(err, debug=debug)
            return 1

    # Convenience: allow `jav script.jav`, `jav script.jbc`, or `jav day78` (finds `day78.jav`)
    if command.endswith(".jav") or command.endswith(".jbc") or Path(f"{command}.jav").is_file():
        return run_file(
            command,
            debug=debug,
            sandbox_dir=sandbox_dir,
            engine=engine,
            optimize=optimize,
            opt_level=opt_level,
            use_regalloc=use_regalloc,
        )

    print(
        f"Error: Unknown command '{command}'.\n\nSuggestion: Run 'jav help' to see available commands.",
        file=sys.stderr,
    )
    return 1


def cmd_gui(args: list[str], *, debug: bool = False, opt_level: int = 1) -> int:
    """Handle `jav gui info | check | package <file.jav> [--name N] [--icon P] [--out DIR]`."""
    import json as _json
    import os as _os
    import shutil as _shutil
    import subprocess as _sp

    if not args or args[0] in ("info", "check"):
        from native.linker import ensure_gui_backend

        sub = args[0] if args else "info"
        so = ensure_gui_backend()
        plugins_dir = Path("/usr/lib/x86_64-linux-gnu/qt6/plugins/platforms")
        plugins = sorted(p.name for p in plugins_dir.glob("*.so")) if plugins_dir.is_dir() else []
        display = _os.environ.get("DISPLAY") or "<unset>"
        wayland = _os.environ.get("WAYLAND_DISPLAY") or "<unset>"
        qt_ver = "unknown"
        qcfg = Path("/usr/include/x86_64-linux-gnu/qt6/QtCore/qconfig.h")
        if qcfg.is_file():
            for ln in qcfg.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "QT_VERSION_STR" in ln:
                    qt_ver = ln.split('"')[1] if '"' in ln else qt_ver
                    break
        print(f"JAV Native GUI Runtime (ABI v9):")
        print(f"  backend:    {'qt6' if so else 'unavailable'}")
        print(f"  qt_version: {qt_ver}")
        print(f"  library:    {so if so else '<not built>'}")
        print(f"  DISPLAY:    {display}")
        print(f"  WAYLAND:    {wayland}")
        print(f"  platforms:  {', '.join(plugins) if plugins else '<none>'}")
        print(f"  headless:   {'yes (QT_QPA_PLATFORM=offscreen)' if 'libqoffscreen.so' in plugins else 'no'}")
        print(f"  packager:   Linux desktop bundle (AppImage requires external appimagetool)")
        if sub == "check" and not so:
            print("Error: Native GUI backend (libjav_gui_qt6.so) is unavailable.", file=sys.stderr)
            return 1
        return 0

    if args[0] == "package":
        rem = args[1:]
        if not rem:
            print("Error: Missing .jav file for 'jav gui package'.\nUsage: jav gui package app.jav [--name MyApp] [--icon icon.svg] [--out dist/]", file=sys.stderr)
            return 1
        src_path = Path(_resolve_jav_path(rem[0]))
        if not src_path.is_file():
            print(f"Error: File not found: {src_path}", file=sys.stderr)
            return 1
        app_name, rem2 = _extract_flag_value(rem[1:], "--name")
        icon_path, rem3 = _extract_flag_value(rem2, "--icon")
        out_dir_str, _ = _extract_flag_value(rem3, "--out")
        slug = (app_name or src_path.stem).strip().replace(" ", "_").lower()
        display_name = app_name or src_path.stem
        bundle_dir = Path(out_dir_str) if out_dir_str else Path("dist") / slug
        bin_dir = bundle_dir / "bin"
        apps_dir = bundle_dir / "share" / "applications"
        icons_dir = bundle_dir / "share" / "icons"
        bin_dir.mkdir(parents=True, exist_ok=True)
        apps_dir.mkdir(parents=True, exist_ok=True)

        from native.executable import compile_to_native
        from native.linker import ensure_gui_backend

        gui_so = ensure_gui_backend()
        exe_out = bin_dir / slug
        res = compile_to_native(src_path, output_path=exe_out, opt_level=opt_level, debug=debug)
        if gui_so and gui_so.is_file():
            _shutil.copy2(gui_so, bin_dir / gui_so.name)
        icon_entry = ""
        if icon_path:
            ic_p = Path(icon_path)
            if not ic_p.is_file():
                print(f"Error: Icon file not found: {ic_p}", file=sys.stderr)
                return 1
            icons_dir.mkdir(parents=True, exist_ok=True)
            dst_ic = icons_dir / ic_p.name
            _shutil.copy2(ic_p, dst_ic)
            icon_entry = f"Icon={dst_ic.resolve()}\n"
        res_src = src_path.parent / "resources"
        if res_src.is_dir():
            _shutil.copytree(res_src, bundle_dir / "resources", dirs_exist_ok=True)

        desktop_file = apps_dir / f"{slug}.desktop"
        desktop_file.write_text(
            f"[Desktop Entry]\nType=Application\nName={display_name}\n"
            f"Exec={exe_out.resolve()}\n{icon_entry}Terminal=false\nCategories=Utility;\n",
            encoding="utf-8",
        )
        ldd_out = ""
        if _shutil.which("ldd"):
            ldd_proc = _sp.run(["ldd", str(exe_out)], capture_output=True, text=True, timeout=15)
            ldd_out = ldd_proc.stdout.strip()
        manifest = {
            "name": display_name,
            "slug": slug,
            "executable": str(exe_out.resolve()),
            "desktop_entry": str(desktop_file.resolve()),
            "gui_backend": gui_so.name if gui_so else None,
            "target": res.target_triple,
            "abi_version": res.abi_version,
            "size_bytes": res.size_bytes,
            "ldd": ldd_out.splitlines(),
            "format": "linux-desktop-bundle",
        }
        (bundle_dir / "manifest.json").write_text(_json.dumps(manifest, indent=2), encoding="utf-8")
        print(f"Packaged JAV Desktop App Bundle: {bundle_dir}")
        print(f"  executable: {exe_out}")
        print(f"  desktop:    {desktop_file}")
        print(f"  manifest:   {bundle_dir / 'manifest.json'}")
        return 0

    print(f"Error: Unknown 'jav gui' subcommand '{args[0]}'. Expected: info, check, or package.", file=sys.stderr)
    return 1


def cmd_android(args: list[str]) -> int:
    """Handle `jav android info|check|doctor|devices|logs|build|package|inspect|install|run|clean`."""
    from android import (
        build_android_apk,
        clean_android_project,
        detect_android_toolchain,
        format_doctor_report,
        inspect_apk,
        install_apk,
        launch_app,
        list_devices,
        load_android_config,
        read_logcat,
    )

    if not args or args[0] in ("info", "check", "doctor"):
        sub = args[0] if args else "info"
        rep = detect_android_toolchain()
        print(format_doctor_report(rep))
        if sub == "check" and not rep.can_build_apk:
            return 1
        return 0

    sub = args[0]
    rem = args[1:]

    if sub == "init":
        from android import init_android_project

        force = "--force" in rem
        clean_r = [a for a in rem if a != "--force"]
        name_val, clean_r = _extract_flag_value(clean_r, "--name")
        pkg_val, clean_r = _extract_flag_value(clean_r, "--package")
        target_dir = Path(clean_r[0]) if clean_r else Path(name_val or "MyAndroidApp")
        try:
            manifest_path = init_android_project(
                target_dir,
                app_name=name_val,
                package_id=pkg_val,
                force=force,
            )
            print(f"Initialized JAV v1.9.0 Android project: {target_dir} ({manifest_path})")
            return 0
        except Exception as err:
            print(f"Error: {err}", file=sys.stderr)
            return 1

    if sub == "camera":
        action = rem[0] if rem else "check"
        if action not in ("check", "info"):
            print(f"Error: Unknown 'jav android camera' subcommand '{action}'. Expected: check.", file=sys.stderr)
            return 1
        devs = list_devices()
        print("Android Camera2 API: implemented in android_camera module (Android ABI v5).")
        print("  Required permission: android.permission.CAMERA (explicit in jav.toml).")
        print(f"  Connected devices:   {len(devs)} ({', '.join(d.serial for d in devs) if devs else 'none — device test pending'})")
        return 0

    if sub == "sensors":
        action = rem[0] if rem else "list"
        if action not in ("list", "check"):
            print(f"Error: Unknown 'jav android sensors' subcommand '{action}'. Expected: list.", file=sys.stderr)
            return 1
        print("Supported Android sensor types (android_sensors, Android ABI v5):")
        for s in (
            "accelerometer (m/s^2)",
            "magnetometer (uT)",
            "gyroscope (rad/s)",
            "light (lx)",
            "pressure (hPa)",
            "proximity (cm)",
            "gravity (m/s^2)",
            "linear_acceleration (m/s^2)",
            "rotation_vector (unitless)",
            "step_detector (event)",
            "step_counter (steps)",
        ):
            print(f"  - {s}")
        return 0

    if sub == "location":
        action = rem[0] if rem else "check"
        if action not in ("check", "info"):
            print(f"Error: Unknown 'jav android location' subcommand '{action}'. Expected: check.", file=sys.stderr)
            return 1
        devs = list_devices()
        print("Android LocationManager API: implemented in android_location module (Android ABI v5).")
        print("  Required permission: fine_location or coarse_location (never auto-enabled).")
        print(f"  Connected devices:   {len(devs)} ({', '.join(d.serial for d in devs) if devs else 'none — device test pending'})")
        return 0

    if sub == "devices":
        try:
            devs = list_devices()
        except Exception as err:
            print(f"Error: {err}", file=sys.stderr)
            return 1
        if not devs:
            print("No Android devices connected.")
            return 0
        for d in devs:
            extra = f"  ({d.model}, API {d.api}, {d.abi})" if d.model else ""
            print(f"  {d.serial}  [{d.state}]{extra}")
        return 0

    if sub == "logs":
        lines_str, rem2 = _extract_flag_value(rem, "--lines")
        serial, _ = _extract_flag_value(rem2, "--device")
        try:
            print(read_logcat(lines=int(lines_str) if lines_str else 80, serial=serial))
        except Exception as err:
            print(f"Error: {err}", file=sys.stderr)
            return 1
        return 0

    if sub == "inspect":
        if not rem:
            print("Error: Missing APK path for 'jav android inspect'.", file=sys.stderr)
            return 1
        try:
            info = inspect_apk(Path(rem[0]))
            for k, v in info.items():
                print(f"  {k}: {v}")
            return 0
        except Exception as err:
            print(f"Error: {err}", file=sys.stderr)
            return 1

    if sub == "clean":
        proj_dir = Path(rem[0]) if rem else Path.cwd()
        removed = clean_android_project(proj_dir)
        print(f"Cleaned Android build output in {proj_dir}." if removed else f"Nothing to clean in {proj_dir}.")
        return 0

    if sub in ("build", "package"):
        release = "--release" in rem
        clean_r = [a for a in rem if a != "--release"]
        out_str, clean_r = _extract_flag_value(clean_r, "--output")
        ks_str, clean_r = _extract_flag_value(clean_r, "--keystore")
        alias_str, clean_r = _extract_flag_value(clean_r, "--key-alias")
        proj_dir = Path(clean_r[0]) if clean_r else Path.cwd()
        try:
            res = build_android_apk(
                proj_dir,
                release=release,
                output_apk=Path(out_str) if out_str else None,
                keystore_path=Path(ks_str) if ks_str else None,
                key_alias=alias_str,
            )
            print(f"Built Android APK ({res.build_mode}): {res.apk_path}")
            print(f"  package:           {res.package_id}")
            print(f"  size:              {res.size_bytes} bytes")
            print(f"  signature_valid:   {res.signature_verified}")
            print(f"  native_so_bundled: {res.native_so_bundled}")
            for w in res.warnings:
                print(f"  warning:           {w}")
            return 0
        except Exception as err:
            print(f"Error: {err}", file=sys.stderr)
            return 1

    if sub in ("install", "run"):
        serial, rem2 = _extract_flag_value(rem, "--device")
        proj_dir = Path(rem2[0]) if rem2 else Path.cwd()
        try:
            cfg = load_android_config(proj_dir)
            apk = proj_dir / "build" / "android" / f"{proj_dir.name}-debug.apk"
            if not apk.is_file():
                res = build_android_apk(proj_dir)
                apk = res.apk_path
            ip = install_apk(apk, serial=serial)
            if ip.returncode != 0:
                print(f"Error installing APK:\n{ip.stderr or ip.stdout}", file=sys.stderr)
                return 1
            print(f"Installed {apk} ({cfg.package_id}).")
            if sub == "run":
                lp = launch_app(cfg.package_id, serial=serial)
                if lp.returncode != 0:
                    print(f"Error launching app:\n{lp.stderr or lp.stdout}", file=sys.stderr)
                    return 1
                print(f"Launched {cfg.package_id}/{cfg.package_id}.JavBootstrapActivity.")
            return 0
        except Exception as err:
            print(f"Error: {err}", file=sys.stderr)
            return 1

    print(
        f"Error: Unknown 'jav android' subcommand '{sub}'.\n"
        "Expected: init, info, check, doctor, camera, sensors, location, devices, logs, build, package, inspect, install, run, clean.",
        file=sys.stderr,
    )
    return 1


def cmd_toolchain(args: list[str]) -> int:
    """Handle `jav toolchain info | check | doctor | verify`."""
    import shutil as _shutil

    sub = args[0] if args else "info"
    if sub not in ("info", "check", "doctor", "verify"):
        print(f"Error: Unknown 'jav toolchain' subcommand '{sub}'. Expected: info, check, doctor, verify.", file=sys.stderr)
        return 1
    if sub == "verify":
        from native.toolchain import assemble_x86_64, link_elf64_exec, write_archive, write_elf64_rel

        asm_src = ".text\n.globl _start\n_start:\n    movq $0, %rdi\n    movq $60, %rax\n    syscall\n"
        obj = assemble_x86_64(asm_src, filename="<verify>")
        o_bytes = write_elf64_rel(obj)
        a_bytes = write_archive([("verify.o", o_bytes)])
        exe_bytes = link_elf64_exec([obj], entry_symbol="_start")
        print("JAV v2.0.0 custom toolchain self-verification: OK")
        print(f"  ELF64 object bytes:  {len(o_bytes)}")
        print(f"  Static archive bytes:{len(a_bytes)}")
        print(f"  ELF64 exec bytes:    {len(exe_bytes)}")
        print("  GNU as/ld invoked:   NO")
        return 0

    gcc = _shutil.which("gcc") or _shutil.which("cc") or "<not found>"
    gnu_as = _shutil.which("as") or "<not found>"
    gnu_ld = _shutil.which("ld") or "<not found>"
    print("JAV v2.0.0 Native Toolchain Status (Linux x86-64, ABI v9; Android ABI v5)")
    print("  Custom x86-64 assembler:  READY (independent — zero GNU as)")
    print("  Custom ELF64 writer:      READY (independent — ET_REL EM_X86_64)")
    print("  Custom static archive:    READY (independent — !<arch>\\n reader/writer)")
    print("  Custom ELF64 linker:      READY (static ET_EXEC PT_LOAD — zero GNU ld/gcc)")
    print(f"  Runtime C compiler:       TRANSITIONAL ({gcc})")
    print("  Dynamic libc/OS loader:   PROVIDED BY OS (/lib64/ld-linux-x86-64.so.2)")
    print("  Python bootstrap host:    PRESENT (compiler host only)")
    print("  Fully independent:        NO (partial independence: custom asm/obj/ar/static-link)")
    if sub == "doctor":
        print(f"  Host GNU as:              {gnu_as}")
        print(f"  Host GNU ld:              {gnu_ld}")
    return 0


def cmd_runtime(args: list[str]) -> int:
    """Handle `jav runtime info | check | doctor | memory | verify | gc [stats | collect]`."""
    sub = args[0] if args else "info"
    if sub not in ("info", "check", "doctor", "memory", "verify", "gc"):
        print(
            f"Error: Unknown 'jav runtime' subcommand '{sub}'. "
            "Expected: info, check, doctor, memory, verify, gc.",
            file=sys.stderr,
        )
        return 1
    if sub == "gc":
        gc_sub = args[1] if len(args) > 1 else "info"
        if gc_sub not in ("info", "stats", "collect"):
            print(
                f"Error: Unknown 'jav runtime gc' subcommand '{gc_sub}'. "
                "Expected: stats, collect.",
                file=sys.stderr,
            )
            return 1
        if gc_sub == "info":
            print(f"JAV v{__version__} Freestanding Cycle Collector (native-core, Linux ABI v9)")
            print("  algorithm:     Bacon-Rajan / trial-deletion (iterative O(1)-stack reachability)")
            print("  graph tracking: intrusive doubly-linked list (JavGCHeader.gc_prev/gc_next)")
            print("  states:        1=LIVE, 2=DYING, 3=FRONTIER, 4=REACHABLE, 5=UNREACHABLE")
            print("  auto trigger:  every 64 releases leaving refcount > 0 (configurable)")
            print("  API:           jav_core_gc_collect, jav_core_gc_stats, jav_core_gc_enable/disable")
            print("  display:       cycle-aware stack prints `[...]` (max depth 64)")
            print("  threading:     single-threaded (atomic refcounting deferred)")
            return 0
        import subprocess as _sp
        import tempfile as _tf
        from native.runtime_core import build_core_archive as _bca
        from native.toolchain import assemble_x86_64 as _asm, link_elf64_exec as _lnk

        demo_asm = """
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    subq $64, %rsp
    pushq %rbx
    pushq %r12
    # Create unreachable 2-node cycle A <-> B
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %r12
    movq %rbx, %rdi
    movq %r12, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    movq %r12, %rdi
    movq %rbx, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    # Drop external roots
    movq %rbx, %rdi
    call jav_rt_list_release
    movq %r12, %rdi
    call jav_rt_list_release
    # Explicit cycle collection
    call jav_core_gc_collect
    leaq -64(%rbp), %rdi
    call jav_core_gc_stats
    # Emit: collections, examined, candidates, reachable, cyclic, reclaimed, bytes, live_objects
    movq -64(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq -56(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq -48(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq -40(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq -32(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq -24(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq -16(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq jav_core_live_objects(%rip), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    xorq %rax, %rax
    popq %r12
    popq %rbx
    movq %rbp, %rsp
    popq %rbp
    ret
"""
        with _tf.TemporaryDirectory(prefix="jav_gc_cli_") as tmp:
            core_ar, _ = _bca()
            obj = _asm(demo_asm, filename="gc_cli_demo.s")
            exe_bytes = _lnk([obj], entry_symbol="_start", archives=[("libjav_core.a", core_ar)])
            exe = Path(tmp) / "gc_cli_demo"
            exe.write_bytes(exe_bytes)
            exe.chmod(0o755)
            out = _sp.run([str(exe)], capture_output=True, text=True, check=True)
            vals = out.stdout.strip().splitlines()
            print(f"JAV v{__version__} native-core cycle GC ({gc_sub}) — self-contained freestanding run:")
            print(f"  collections:     {vals[0]}")
            print(f"  examined:        {vals[1]}")
            print(f"  candidates:      {vals[2]}")
            print(f"  reachable:       {vals[3]}")
            print(f"  cyclic found:    {vals[4]}")
            print(f"  reclaimed objs:  {vals[5]}")
            print(f"  reclaimed bytes: {vals[6]}")
            print(f"  live after gc:   {vals[7]}")
            print("  libc/gcc/as/ld used: NO")
        return 0
    if sub == "verify":
        import tempfile as _tf
        from native.executable import compile_to_native as _ctn

        with _tf.TemporaryDirectory(prefix="jav_rt_verify_") as tmp:
            p = Path(tmp) / "v.jav"
            exe = Path(tmp) / "v_bin"
            p.write_text('let xs = [1, 2, 3]\nappend with xs, 4\nshow xs\n', encoding="utf-8")
            res = _ctn(p, output_path=exe, opt_level=1, runtime_profile="native-core")
            import subprocess as _sp
            out = _sp.run([str(exe)], capture_output=True, text=True, check=True)
            print(f"JAV v{__version__} native-core runtime verification: OK")
            print(f"  binary bytes: {res.size_bytes}")
            print(f"  output:       {out.stdout.strip()}")
            print("  libc/gcc/as/ld used: NO")
        return 0
    print(f"JAV v{__version__} Runtime Profiles (Linux ABI v9; Android ABI v5)")
    print("  native-core:    freestanding x86-64 (mmap/munmap allocator, JavStr, JavList, trial-deletion cycle GC, ZERO gcc/as/ld/libc)")
    print("  compatibility:  full C11 libjav_rt.a (dicts, cycle GC, exceptions, closures, net, OpenSSL, SQLite, Qt6, pthreads)")
    print("  extended:       reserved for explicitly declared external system libraries")
    if sub in ("memory", "doctor"):
        print("  native-core memory stats globals: jav_core_alloc_count, jav_core_free_count,")
        print("                                    jav_core_live_objects, jav_core_live_bytes, jav_core_peak_bytes")
        print("  freed-address guard: bounded 64-slot ring buffer (not universal; reuse can alias stale ptrs).")
        print("  cycle collector:     Bacon-Rajan trial-deletion GC (direct & indirect cycles collected; `[...]` display).")
        print("  threading model:     single-threaded (atomic refcounting deferred).")
    return 0


def cmd_assemble(args: list[str]) -> int:
    """Handle `jav assemble <file.s|file.jav> [-o out.o]` using JAV's custom x86-64 assembler."""
    out_str, clean = _extract_flag_value(args, "-o")
    if not out_str:
        out_str, clean = _extract_flag_value(clean, "--output")
    if not clean:
        print("Error: Missing input file for 'jav assemble'.", file=sys.stderr)
        return 1
    in_path = Path(clean[0])
    if not in_path.is_file():
        print(f"Error: File not found: {in_path}", file=sys.stderr)
        return 1
    try:
        from native.toolchain import assemble_x86_64, write_elf64_rel

        if in_path.suffix == ".jav":
            from native.backend.x86_64_sysv import X86_64SysVBackend
            from native.executable import compile_source_to_ir

            ir_mod = compile_source_to_ir(in_path.read_text(encoding="utf-8"), filename=str(in_path))
            asm_src = X86_64SysVBackend().emit_assembly(ir_mod, debug=False, use_regalloc=True)
        else:
            asm_src = in_path.read_text(encoding="utf-8")
        obj = assemble_x86_64(asm_src, filename=str(in_path))
        out_path = Path(out_str) if out_str else in_path.with_suffix(".o")
        out_path.write_bytes(write_elf64_rel(obj))
        print(f"Assembled (jav-x86_64-assembler): {out_path} ({out_path.stat().st_size} bytes)")
        return 0
    except Exception as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1


def cmd_link(args: list[str]) -> int:
    """Handle `jav link <file.o|file.a...> [-o out] [--entry _start]` using JAV's custom ELF64 linker."""
    out_str, clean = _extract_flag_value(args, "-o")
    if not out_str:
        out_str, clean = _extract_flag_value(clean, "--output")
    entry_sym, clean = _extract_flag_value(clean, "--entry")
    if not clean:
        print("Error: Missing input object file(s) for 'jav link'.", file=sys.stderr)
        return 1
    in_paths = [Path(p) for p in clean]
    out_path = Path(out_str) if out_str else Path("a.out")
    try:
        from native.toolchain import link_files

        link_files(in_paths, out_path, entry_symbol=entry_sym or "_start")
        print(f"Linked (jav-elf64-linker): {out_path} ({out_path.stat().st_size} bytes)")
        return 0
    except Exception as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
