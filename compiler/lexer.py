"""Hand-written lexer (tokenizer) for the JAV programming language."""

from __future__ import annotations

from compiler.errors import JavLexError
from compiler.tokens import KEYWORDS, Token, TokenType

_ESCAPE_MAP: dict[str, str] = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "\\": "\\",
    '"': '"',
    "'": "'",
    "0": "\0",
}

_SINGLE_CHAR_TOKENS: dict[str, TokenType] = {
    "+": TokenType.PLUS,
    "-": TokenType.MINUS,
    "%": TokenType.PERCENT,
    "(": TokenType.LPAREN,
    ")": TokenType.RPAREN,
    "[": TokenType.LBRACKET,
    "]": TokenType.RBRACKET,
    "{": TokenType.LBRACE,
    "}": TokenType.RBRACE,
    ",": TokenType.COMMA,
    ":": TokenType.COLON,
    ".": TokenType.DOT,
}


class Lexer:
    """Converts JAV source text into a flat stream of Token objects."""

    def __init__(self, source: str, filename: str = "<stdin>") -> None:
        self.source = source
        self.filename = filename
        self.source_lines = source.splitlines()
        self.length = len(source)
        self.pos = 0
        self.line = 1
        self.column = 1
        self.tokens: list[Token] = []

    def tokenize(self) -> list[Token]:
        """Scan the full source text and return the resulting token list."""
        while not self._is_at_end():
            ch = self._peek()

            # Horizontal whitespace
            if ch in (" ", "\t", "\r"):
                self._advance()
                continue

            # Newlines (normalized for Windows \r\n and Unix \n)
            if ch == "\n":
                self._emit_newline()
                self._advance()
                continue

            # Comments starting with '#' or '//'
            if ch == "#":
                self._skip_comment()
                continue
            if ch == "/" and self._peek(1) == "/":
                self._skip_comment()
                continue

            # String literals
            if ch in ('"', "'"):
                self._read_string()
                continue

            # Number literals (integers and decimals)
            if ch.isdigit():
                self._read_number()
                continue

            # Identifiers and keywords
            if ch.isalpha() or ch == "_":
                self._read_identifier()
                continue

            # Multi-character and single-character operators
            if self._read_operator():
                continue

            bad_line = self.line
            bad_col = self.column
            bad_char = ch
            self._raise(
                f"Unexpected character: {bad_char!r}",
                line=bad_line,
                column=bad_col,
                suggestion="Remove this character or check whether a string is missing quotes.",
            )

        # Collapse trailing newlines cleanly before EOF
        if self.tokens and self.tokens[-1].type != TokenType.NEWLINE:
            self.tokens.append(Token(TokenType.NEWLINE, "\n", "\n", self.line, self.column))
        self.tokens.append(Token(TokenType.EOF, None, "", self.line, self.column))
        return self.tokens

    def _is_at_end(self) -> bool:
        return self.pos >= self.length

    def _peek(self, offset: int = 0) -> str:
        idx = self.pos + offset
        if idx >= self.length:
            return "\0"
        return self.source[idx]

    def _advance(self) -> str:
        ch = self.source[self.pos]
        self.pos += 1
        if ch == "\n":
            self.line += 1
            self.column = 1
        else:
            self.column += 1
        return ch

    def _emit_newline(self) -> None:
        if self.tokens and self.tokens[-1].type != TokenType.NEWLINE:
            self.tokens.append(Token(TokenType.NEWLINE, "\n", "\n", self.line, self.column))

    def _skip_comment(self) -> None:
        while not self._is_at_end() and self._peek() != "\n":
            self._advance()

    def _read_string(self) -> None:
        start_line = self.line
        start_col = self.column
        quote = self._advance()
        chars: list[str] = []
        raw_parts: list[str] = [quote]

        while not self._is_at_end():
            ch = self._peek()
            if ch == "\\":
                raw_parts.append(self._advance())
                if self._is_at_end():
                    break
                esc = self._advance()
                raw_parts.append(esc)
                if esc in _ESCAPE_MAP:
                    chars.append(_ESCAPE_MAP[esc])
                else:
                    chars.append(esc)
                continue
            if ch == quote:
                raw_parts.append(self._advance())
                value = "".join(chars)
                lexeme = "".join(raw_parts)
                self.tokens.append(Token(TokenType.STRING, value, lexeme, start_line, start_col))
                return
            if ch == "\n":
                self._raise(
                    "Unclosed string literal before end of line.",
                    line=start_line,
                    column=start_col,
                    suggestion=f"Add a closing {quote} quote at the end of the string.",
                )
            raw_parts.append(self._advance())
            chars.append(ch)

        self._raise(
            "Unclosed string literal.",
            line=start_line,
            column=start_col,
            suggestion=f"Add a closing {quote} quote to finish the string.",
        )

    def _read_number(self) -> None:
        start_line = self.line
        start_col = self.column
        start_pos = self.pos
        has_dot = False

        while not self._is_at_end() and self._peek().isdigit():
            self._advance()

        if self._peek() == "." and self._peek(1).isdigit():
            has_dot = True
            self._advance()  # Consume '.'
            while not self._is_at_end() and self._peek().isdigit():
                self._advance()

        lexeme = self.source[start_pos : self.pos]
        value: int | float = float(lexeme) if has_dot else int(lexeme)
        self.tokens.append(Token(TokenType.NUMBER, value, lexeme, start_line, start_col))

    def _read_identifier(self) -> None:
        start_line = self.line
        start_col = self.column
        start_pos = self.pos

        while not self._is_at_end() and (self._peek().isalnum() or self._peek() == "_"):
            self._advance()

        lexeme = self.source[start_pos : self.pos]
        token_type = KEYWORDS.get(lexeme, TokenType.IDENTIFIER)
        value: object
        if token_type == TokenType.TRUE:
            value = True
        elif token_type == TokenType.FALSE:
            value = False
        elif token_type == TokenType.NOTHING:
            value = None
        else:
            value = lexeme

        self.tokens.append(Token(token_type, value, lexeme, start_line, start_col))

    def _read_operator(self) -> bool:
        line = self.line
        col = self.column
        ch = self._peek()
        nxt = self._peek(1)

        # Two-character operators
        if ch == "-" and nxt == ">":
            self._advance()
            self._advance()
            self.tokens.append(Token(TokenType.ARROW, "->", "->", line, col))
            return True
        if ch == "*" and nxt == "*":
            self._advance()
            self._advance()
            self.tokens.append(Token(TokenType.POWER, "**", "**", line, col))
            return True
        if ch == "=" and nxt == "=":
            self._advance()
            self._advance()
            self.tokens.append(Token(TokenType.EQ, "==", "==", line, col))
            return True
        if ch == "!" and nxt == "=":
            self._advance()
            self._advance()
            self.tokens.append(Token(TokenType.NEQ, "!=", "!=", line, col))
            return True
        if ch == "<" and nxt == "=":
            self._advance()
            self._advance()
            self.tokens.append(Token(TokenType.LTE, "<=", "<=", line, col))
            return True
        if ch == ">" and nxt == "=":
            self._advance()
            self._advance()
            self.tokens.append(Token(TokenType.GTE, ">=", ">=", line, col))
            return True

        # Single-character operators and punctuation
        if ch == "*":
            self._advance()
            self.tokens.append(Token(TokenType.STAR, "*", "*", line, col))
            return True
        if ch == "/":
            self._advance()
            self.tokens.append(Token(TokenType.SLASH, "/", "/", line, col))
            return True
        if ch == "<":
            self._advance()
            self.tokens.append(Token(TokenType.LT, "<", "<", line, col))
            return True
        if ch == ">":
            self._advance()
            self.tokens.append(Token(TokenType.GT, ">", ">", line, col))
            return True
        if ch == "=":
            self._advance()
            self.tokens.append(Token(TokenType.ASSIGN_SIGN, "=", "=", line, col))
            return True

        single = _SINGLE_CHAR_TOKENS.get(ch)
        if single is not None:
            self._advance()
            self.tokens.append(Token(single, ch, ch, line, col))
            return True

        if ch == "!":
            self._raise(
                "Unexpected character: '!'",
                line=line,
                column=col,
                suggestion="Use 'not' for logical negation or '!=' / 'is not' for inequality.",
            )

        return False

    def _raise(self, message: str, *, line: int, column: int, suggestion: str) -> None:
        source_line = self.source_lines[line - 1] if 1 <= line <= len(self.source_lines) else None
        raise JavLexError(
            message,
            filename=self.filename,
            line=line,
            column=column,
            suggestion=suggestion,
            source_line=source_line,
        )
