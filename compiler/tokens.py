"""Token types and Token representation for the JAV lexer."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Any


class TokenType(Enum):
    """All token kinds recognized by the JAV lexer."""

    # Literals
    NUMBER = auto()
    STRING = auto()
    TRUE = auto()
    FALSE = auto()
    NOTHING = auto()
    IDENTIFIER = auto()

    # Core keywords
    SET = auto()
    LET = auto()
    TO = auto()
    SHOW = auto()
    IF = auto()
    ELSE = auto()
    END = auto()
    REPEAT = auto()
    WHILE = auto()
    FOR = auto()
    IN = auto()
    FUNCTION = auto()
    WITH = auto()
    RETURN = auto()
    AWAIT = auto()
    CALL = auto()
    STOP = auto()
    SKIP = auto()
    IMPORT = auto()
    AS = auto()
    TRY = auto()
    CATCH = auto()
    FAIL = auto()

    # Logical & comparison keywords
    IS = auto()
    NOT = auto()
    AND = auto()
    OR = auto()
    EQUALS = auto()
    CONTAINS = auto()

    # Arithmetic operators
    PLUS = auto()
    MINUS = auto()
    STAR = auto()
    SLASH = auto()
    PERCENT = auto()
    POWER = auto()

    # Symbol comparison operators
    EQ = auto()
    NEQ = auto()
    LT = auto()
    GT = auto()
    LTE = auto()
    GTE = auto()
    ASSIGN_SIGN = auto()  # Used for `let x = val` and helpful hints on `set x = val`
    ARROW = auto()        # `->` for function return type annotations

    # Punctuation
    LPAREN = auto()
    RPAREN = auto()
    LBRACKET = auto()
    RBRACKET = auto()
    LBRACE = auto()
    RBRACE = auto()
    COMMA = auto()
    COLON = auto()
    DOT = auto()

    # Structure
    NEWLINE = auto()
    EOF = auto()


KEYWORDS: dict[str, TokenType] = {
    "set": TokenType.SET,
    "let": TokenType.LET,
    "to": TokenType.TO,
    "show": TokenType.SHOW,
    "if": TokenType.IF,
    "else": TokenType.ELSE,
    "end": TokenType.END,
    "repeat": TokenType.REPEAT,
    "while": TokenType.WHILE,
    "for": TokenType.FOR,
    "in": TokenType.IN,
    "function": TokenType.FUNCTION,
    "with": TokenType.WITH,
    "return": TokenType.RETURN,
    "await": TokenType.AWAIT,
    "call": TokenType.CALL,
    "stop": TokenType.STOP,
    "skip": TokenType.SKIP,
    "import": TokenType.IMPORT,
    "as": TokenType.AS,
    "try": TokenType.TRY,
    "catch": TokenType.CATCH,
    "fail": TokenType.FAIL,
    "true": TokenType.TRUE,
    "false": TokenType.FALSE,
    "nothing": TokenType.NOTHING,
    "is": TokenType.IS,
    "not": TokenType.NOT,
    "and": TokenType.AND,
    "or": TokenType.OR,
    "equals": TokenType.EQUALS,
    "contains": TokenType.CONTAINS,
}


@dataclass(frozen=True)
class Token:
    """A single lexical token with source location metadata."""

    type: TokenType
    value: Any
    lexeme: str
    line: int
    column: int

    def __repr__(self) -> str:
        return f"Token({self.type.name}, {self.lexeme!r}, {self.line}:{self.column})"
