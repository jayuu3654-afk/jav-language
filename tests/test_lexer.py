"""Automated tests for the JAV lexer."""

from __future__ import annotations

import pytest

from compiler.errors import JavLexError
from compiler.lexer import Lexer
from compiler.tokens import TokenType


def _types(source: str) -> list[TokenType]:
    return [t.type for t in Lexer(source).tokenize()]


def test_basic_statement_tokens() -> None:
    tokens = Lexer('set name to "Javed"\nshow name').tokenize()
    assert [t.type for t in tokens] == [
        TokenType.SET,
        TokenType.IDENTIFIER,
        TokenType.TO,
        TokenType.STRING,
        TokenType.NEWLINE,
        TokenType.SHOW,
        TokenType.IDENTIFIER,
        TokenType.NEWLINE,
        TokenType.EOF,
    ]
    assert tokens[1].value == "name"
    assert tokens[3].value == "Javed"


def test_numbers_and_decimals() -> None:
    tokens = Lexer("42 3.14 0 100.25").tokenize()
    values = [t.value for t in tokens if t.type == TokenType.NUMBER]
    assert values == [42, 3.14, 0, 100.25]
    assert type(values[0]) is int
    assert type(values[1]) is float


def test_string_quotes_and_escapes() -> None:
    tokens = Lexer(r'"hello\nworld"').tokenize()
    assert tokens[0].value == "hello\nworld"

    tokens2 = Lexer("'it\\'s\\tfine'").tokenize()
    assert tokens2[0].value == "it's\tfine"


def test_booleans_and_nothing() -> None:
    tokens = Lexer("true false nothing").tokenize()
    assert [t.type for t in tokens[:3]] == [
        TokenType.TRUE,
        TokenType.FALSE,
        TokenType.NOTHING,
    ]
    assert [t.value for t in tokens[:3]] == [True, False, None]


def test_comments_ignored_both_styles() -> None:
    source = """
    # Python-style comment
    set a to 1  // C-style comment
    # Another comment
    show a
    """
    tokens = Lexer(source).tokenize()
    meaningful = [t.lexeme for t in tokens if t.type not in (TokenType.NEWLINE, TokenType.EOF)]
    assert meaningful == ["set", "a", "to", "1", "show", "a"]


def test_operators_and_punctuation() -> None:
    source = "+ - * / % ** == != < <= > >= ( ) [ ] { } , : ."
    expected = [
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
        TokenType.LPAREN,
        TokenType.RPAREN,
        TokenType.LBRACKET,
        TokenType.RBRACKET,
        TokenType.LBRACE,
        TokenType.RBRACE,
        TokenType.COMMA,
        TokenType.COLON,
        TokenType.DOT,
        TokenType.NEWLINE,
        TokenType.EOF,
    ]
    assert _types(source) == expected


def test_single_equals_and_bang_error() -> None:
    tokens = Lexer("set x = 5").tokenize()
    assert TokenType.ASSIGN_SIGN in [t.type for t in tokens]

    with pytest.raises(JavLexError) as exc_info:
        Lexer("if !flag").tokenize()
    assert "not" in str(exc_info.value)


def test_unclosed_string_raises_helpful_error() -> None:
    with pytest.raises(JavLexError) as exc_info:
        Lexer('set name to "Javed', filename="bad.jav").tokenize()
    msg = str(exc_info.value)
    assert "Error in bad.jav, line 1:" in msg
    assert "Unclosed string literal" in msg
    assert "Suggestion:" in msg


def test_unexpected_character_reports_location() -> None:
    with pytest.raises(JavLexError) as exc_info:
        Lexer("set a to 1\nset b to @", filename="sym.jav").tokenize()
    msg = str(exc_info.value)
    assert "Error in sym.jav, line 2:" in msg
    assert "@" in msg
