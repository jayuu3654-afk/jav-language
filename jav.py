#!/usr/bin/env python3
"""Command-line interface and interactive REPL for the JAV programming language."""

from __future__ import annotations

import pprint
import re
import sys
import traceback
from pathlib import Path

from compiler import JavError, __version__
from compiler.interpreter import Interpreter
from compiler.lexer import Lexer
from compiler.parser import Parser
from compiler.runtime import format_value

BANNER = f"""JAV Programming Language v{__version__}
Type JAV code to run it, 'help' for commands, or 'exit' to quit."""

HELP_TEXT = f"""JAV Programming Language v{__version__}

Usage:
  python jav.py                     Start the interactive REPL
  python jav.py run <file.jav>      Run a JAV program
  python jav.py check <file.jav>    Check syntax without running
  python jav.py tokens <file.jav>   Print tokens produced by the lexer
  python jav.py ast <file.jav>      Print the parsed AST
  python jav.py version             Show version information
  python jav.py help                Show this help message

Options:
  --debug                           Show full Python traceback on errors
  --sandbox <dir>                   Restrict file I/O to a specific folder
"""

_BLOCK_OPENERS = {"if", "repeat", "while", "for", "function", "try"}


def _read_source_file(file_path: str) -> tuple[Path, str]:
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


def run_file(file_path: str, *, debug: bool = False, sandbox_dir: str | None = None) -> int:
    """Execute a JAV source file and return a process exit code."""
    try:
        path, source = _read_source_file(file_path)
        resolved_script = path.resolve()
        if sandbox_dir is not None:
            sandbox_root = Path(sandbox_dir).resolve()
        else:
            cwd = Path.cwd().resolve()
            sandbox_root = cwd if resolved_script.is_relative_to(cwd) else resolved_script.parent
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

    if not args:
        return start_repl(debug=debug)

    command = args[0]

    if command in ("version", "--version", "-v"):
        print(f"JAV Programming Language v{__version__}")
        return 0

    if command in ("help", "--help", "-h"):
        print(HELP_TEXT.rstrip())
        return 0

    if command == "repl":
        return start_repl(debug=debug)

    if command == "run":
        if len(args) < 2:
            print(
                "Error: Missing script path.\n\nSuggestion: Run like: python jav.py run examples/hello.jav",
                file=sys.stderr,
            )
            return 1
        sandbox_dir: str | None = None
        if "--sandbox" in args:
            idx = args.index("--sandbox")
            if idx + 1 >= len(args):
                print("Error: Missing directory path after '--sandbox'.", file=sys.stderr)
                return 1
            sandbox_dir = args[idx + 1]
        return run_file(args[1], debug=debug, sandbox_dir=sandbox_dir)

    if command == "check":
        if len(args) < 2:
            print(
                "Error: Missing script path.\n\nSuggestion: Run like: python jav.py check examples/hello.jav",
                file=sys.stderr,
            )
            return 1
        return check_file(args[1], debug=debug)

    if command == "tokens":
        if len(args) < 2:
            print("Error: Missing script path for 'tokens'.", file=sys.stderr)
            return 1
        return show_tokens(args[1], debug=debug)

    if command == "ast":
        if len(args) < 2:
            print("Error: Missing script path for 'ast'.", file=sys.stderr)
            return 1
        return show_ast(args[1], debug=debug)

    # Convenience: allow `python jav.py script.jav`
    if command.endswith(".jav"):
        return run_file(command, debug=debug)

    print(
        f"Error: Unknown command '{command}'.\n\nSuggestion: Run 'python jav.py help' to see available commands.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
