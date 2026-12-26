"""Automatic code formatter for the JAV programming language.

Design:
- Uses a token-aware line scanner (never regex find-and-replace) so string
  literals, escapes, and comments (`#` and `//`) are never corrupted.
- Tracks both block indentation (`if`/`repeat`/`while`/`for`/`function`/`try`/`test`)
  and multiline bracket/brace/paren indentation (`[...]`, `{...}`, `(...)`).
- Re-parses the formatted result with the real JAV parser to guarantee that
  formatting never produces invalid syntax from valid source code.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from compiler.errors import JavError
from compiler.lexer import Lexer
from compiler.parser import Parser
from compiler.tokens import Token, TokenType

INDENT = "    "
_SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "jav_packages", ".pytest_cache"}

_BLOCK_OPENERS = {
    TokenType.IF,
    TokenType.REPEAT,
    TokenType.WHILE,
    TokenType.FOR,
    TokenType.FUNCTION,
    TokenType.TRY,
}
_BINARY_OP_TYPES = {
    TokenType.PLUS,
    TokenType.MINUS,
    TokenType.STAR,
    TokenType.SLASH,
    TokenType.PERCENT,
    TokenType.POWER,
    TokenType.EQ,
    TokenType.NEQ,
    TokenType.LT,
    TokenType.LTE,
    TokenType.GT,
    TokenType.GTE,
    TokenType.ASSIGN_SIGN,
    TokenType.ARROW,
}
_NO_SPACE_BEFORE = {
    TokenType.COMMA,
    TokenType.COLON,
    TokenType.RPAREN,
    TokenType.RBRACKET,
    TokenType.RBRACE,
    TokenType.DOT,
}
_NO_SPACE_AFTER = {
    TokenType.LPAREN,
    TokenType.LBRACKET,
    TokenType.LBRACE,
    TokenType.DOT,
}
_UNARY_PREV = {
    TokenType.LPAREN,
    TokenType.LBRACKET,
    TokenType.LBRACE,
    TokenType.COMMA,
    TokenType.COLON,
    TokenType.PLUS,
    TokenType.MINUS,
    TokenType.STAR,
    TokenType.SLASH,
    TokenType.PERCENT,
    TokenType.POWER,
    TokenType.EQ,
    TokenType.NEQ,
    TokenType.LT,
    TokenType.LTE,
    TokenType.GT,
    TokenType.GTE,
    TokenType.ASSIGN_SIGN,
    TokenType.SHOW,
    TokenType.RETURN,
    TokenType.TO,
    TokenType.IF,
    TokenType.WHILE,
    TokenType.REPEAT,
    TokenType.WITH,
    TokenType.AND,
    TokenType.OR,
    TokenType.NOT,
    TokenType.IS,
    TokenType.IN,
    TokenType.CONTAINS,
    TokenType.EQUALS,
    TokenType.FAIL,
}


@dataclass(frozen=True)
class FormatResult:
    """Result of formatting a single file."""

    path: Path
    changed: bool
    formatted: str


def _split_line_code_and_comment(raw_line: str) -> tuple[str, str]:
    """Split a source line into `(code, comment)` without breaking strings."""
    quote: str | None = None
    i = 0
    n = len(raw_line)
    while i < n:
        ch = raw_line[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue

        if ch in ('"', "'"):
            quote = ch
            i += 1
            continue
        if ch == "#":
            return raw_line[:i].rstrip(), raw_line[i:].rstrip()
        if ch == "/" and i + 1 < n and raw_line[i + 1] == "/":
            return raw_line[:i].rstrip(), raw_line[i:].rstrip()
        i += 1

    return raw_line.rstrip(), ""


def _needs_space(prev: Token, curr: Token, prev_prev: Token | None) -> bool:
    """Determine spacing between two adjacent tokens on the same line."""
    if curr.type in _NO_SPACE_BEFORE:
        return False
    if prev.type in _NO_SPACE_AFTER:
        return False

    # Keep `fn(args)` tight when `(` follows a callable identifier/postfix
    if curr.type == TokenType.LPAREN:
        if prev.type in (TokenType.IDENTIFIER, TokenType.RPAREN, TokenType.RBRACKET):
            return False

    # Keep `items[0]` tight
    if curr.type == TokenType.LBRACKET:
        if prev.type in (TokenType.IDENTIFIER, TokenType.RPAREN, TokenType.RBRACKET, TokenType.STRING):
            return False

    # Unary minus: `-5`, `(-x)`, `a + -b`, `return -1`
    if prev.type == TokenType.MINUS:
        if prev_prev is None or prev_prev.type in _UNARY_PREV:
            return False

    # Space after commas and colons
    if prev.type in (TokenType.COMMA, TokenType.COLON):
        return True

    # Space around binary/assignment/arrow operators
    if prev.type in _BINARY_OP_TYPES or curr.type in _BINARY_OP_TYPES:
        return True

    return True


def _format_code_tokens(tokens: list[Token]) -> str:
    parts: list[str] = []
    for idx, tok in enumerate(tokens):
        if idx > 0:
            prev = tokens[idx - 1]
            prev_prev = tokens[idx - 2] if idx >= 2 else None
            if _needs_space(prev, tok, prev_prev):
                parts.append(" ")
        parts.append(tok.lexeme)
    return "".join(parts)


def _is_block_opener(tokens: list[Token]) -> bool:
    if not tokens:
        return False
    first = tokens[0]
    if first.type in _BLOCK_OPENERS:
        return True
    if first.type == TokenType.IDENTIFIER and first.value == "async" and len(tokens) >= 2 and tokens[1].type == TokenType.FUNCTION:
        return True
    if first.type == TokenType.IDENTIFIER and first.value == "test" and len(tokens) >= 2 and tokens[1].type == TokenType.STRING:
        return True
    return False


def format_source(source: str, *, filename: str = "<stdin>", verify_parse: bool = True) -> str:
    """Format JAV source code and return the formatted text."""
    # Check whether the input originally parses cleanly before enforcing round-trip parse safety
    originally_valid = False
    if verify_parse:
        try:
            in_tokens = Lexer(source, filename=filename).tokenize()
            Parser(in_tokens, filename=filename, source_lines=source.splitlines()).parse()
            originally_valid = True
        except JavError:
            originally_valid = False

    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out_lines: list[str] = []
    block_depth = 0
    bracket_depth = 0
    blank_run = 0

    for line_no, raw_line in enumerate(lines, start=1):
        code_part, comment_part = _split_line_code_and_comment(raw_line)
        stripped_code = code_part.strip()

        # Blank line handling (collapse multiple consecutive blank lines to 1)
        if not stripped_code and not comment_part:
            if out_lines and blank_run == 0:
                out_lines.append("")
            blank_run += 1
            continue
        blank_run = 0

        # Standalone comment line
        if not stripped_code and comment_part:
            indent = INDENT * (block_depth + bracket_depth)
            out_lines.append(f"{indent}{comment_part}")
            continue

        # Lex only this line (preserving exact string lexemes and operators)
        try:
            line_tokens = [
                t
                for t in Lexer(stripped_code, filename=filename).tokenize()
                if t.type not in (TokenType.NEWLINE, TokenType.EOF)
            ]
        except JavError:
            # Never corrupt unlexable lines (leave original line intact)
            out_lines.append(raw_line.rstrip())
            continue

        if not line_tokens:
            if comment_part:
                indent = INDENT * (block_depth + bracket_depth)
                out_lines.append(f"{indent}{comment_part}")
            continue

        # Dedent closing brackets/braces/parens before emitting line
        leading_closes = 0
        for tok in line_tokens:
            if tok.type in (TokenType.RBRACKET, TokenType.RBRACE, TokenType.RPAREN):
                leading_closes += 1
            else:
                break

        effective_bracket_depth = max(0, bracket_depth - leading_closes)

        # Dedent `else`, `else if`, `catch`, `end`
        first_type = line_tokens[0].type
        if bracket_depth == 0 and first_type in (TokenType.END, TokenType.ELSE, TokenType.CATCH):
            block_depth = max(0, block_depth - 1)

        indent_level = block_depth + effective_bracket_depth
        formatted_code = _format_code_tokens(line_tokens)
        if comment_part:
            out_lines.append(f"{INDENT * indent_level}{formatted_code}  {comment_part}")
        else:
            out_lines.append(f"{INDENT * indent_level}{formatted_code}")

        # Update bracket depth after emitting line
        for tok in line_tokens:
            if tok.type in (TokenType.LBRACKET, TokenType.LBRACE, TokenType.LPAREN):
                bracket_depth += 1
            elif tok.type in (TokenType.RBRACKET, TokenType.RBRACE, TokenType.RPAREN):
                bracket_depth = max(0, bracket_depth - 1)

        # Update block depth after emitting line
        if bracket_depth == 0 and (
            _is_block_opener(line_tokens) or first_type in (TokenType.ELSE, TokenType.CATCH)
        ):
            block_depth += 1

    # Trim trailing blank lines and guarantee a single final newline
    while out_lines and out_lines[-1] == "":
        out_lines.pop()

    result = ("\n".join(out_lines) + "\n") if out_lines else ""

    if originally_valid and verify_parse:
        out_tokens = Lexer(result, filename=filename).tokenize()
        Parser(out_tokens, filename=filename, source_lines=result.splitlines()).parse()

    return result


def format_file(path: Path, *, write: bool = False) -> FormatResult:
    """Format a single `.jav` file on disk."""
    original = path.read_text(encoding="utf-8")
    formatted = format_source(original, filename=str(path))
    changed = formatted != original
    if write and changed:
        path.write_text(formatted, encoding="utf-8")
    return FormatResult(path=path, changed=changed, formatted=formatted)


def discover_jav_files(target: Path) -> list[Path]:
    """Return `.jav` file paths for a file or recursively within a directory."""
    if target.is_file():
        return [target]
    files: list[Path] = []
    for item in sorted(target.rglob("*.jav")):
        if any(part in _SKIP_DIRS for part in item.parts):
            continue
        files.append(item)
    return files


def format_path(target: Path, *, write: bool = False) -> list[FormatResult]:
    """Format a single file or all `.jav` files in a project directory."""
    return [format_file(p, write=write) for p in discover_jav_files(target)]
