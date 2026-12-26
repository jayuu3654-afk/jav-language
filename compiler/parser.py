"""Recursive-descent parser converting JAV tokens into an AST."""

from __future__ import annotations

from compiler.ast_nodes import (
    AwaitExpr,
    BinaryExpr,
    CallExpr,
    DictEntry,
    DictExpr,
    ElseIfBranch,
    ExpectStmt,
    Expr,
    ExprStmt,
    FailStmt,
    ForEachStmt,
    FunctionStmt,
    Identifier,
    IfStmt,
    ImportStmt,
    IndexExpr,
    ListExpr,
    LiteralExpr,
    MemberExpr,
    Program,
    RepeatStmt,
    ReturnStmt,
    SetStmt,
    ShowStmt,
    SkipStmt,
    Statement,
    StopStmt,
    TestStmt,
    TryStmt,
    UnaryExpr,
    WhileStmt,
)
from compiler.errors import JavParseError
from compiler.tokens import Token, TokenType


class Parser:
    """Parses a flat token stream into a JAV Program AST."""

    def __init__(
        self,
        tokens: list[Token],
        *,
        filename: str = "<stdin>",
        source_lines: list[str] | None = None,
    ) -> None:
        self.tokens = tokens
        self.filename = filename
        self.source_lines = source_lines or []
        self.pos = 0

    def parse(self) -> Program:
        """Parse the complete token stream into a Program node."""
        statements: list[Statement] = []
        self._skip_newlines()

        while not self._is_at_end():
            if self._check(TokenType.ELSE):
                self._raise(
                    self._peek(),
                    "Unexpected 'else' without a matching 'if'.",
                    suggestion="Place 'else' inside an 'if ... end' block.",
                )
            if self._check(TokenType.CATCH):
                self._raise(
                    self._peek(),
                    "Unexpected 'catch' without a matching 'try'.",
                    suggestion="Place 'catch' inside a 'try ... end' block.",
                )
            if self._check(TokenType.END):
                self._raise(
                    self._peek(),
                    "Unexpected 'end' without an opening block.",
                    suggestion="Remove the extra 'end' or check matching 'if', 'repeat', 'while', 'for', 'function', or 'try'.",
                )

            statements.append(self._parse_statement())
            self._skip_newlines()

        return Program(statements=statements, line=1, column=1)

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _parse_statement(self) -> Statement:
        tok = self._peek()

        if tok.type == TokenType.SHOW:
            stmt: Statement = self._parse_show()
        elif tok.type in (TokenType.SET, TokenType.LET):
            stmt = self._parse_set()
        elif tok.type == TokenType.IDENTIFIER and tok.value == "test" and self._peek(1).type == TokenType.STRING:
            return self._parse_test()
        elif tok.type == TokenType.IDENTIFIER and tok.value == "expect" and self._looks_like_expect():
            stmt = self._parse_expect()
        elif tok.type == TokenType.IF:
            return self._parse_if()
        elif tok.type == TokenType.REPEAT:
            return self._parse_repeat()
        elif tok.type == TokenType.WHILE:
            return self._parse_while()
        elif tok.type == TokenType.FOR:
            return self._parse_for()
        elif tok.type == TokenType.IDENTIFIER and tok.value == "async" and self._peek(1).type == TokenType.FUNCTION:
            self._advance()  # Consume contextual 'async'
            return self._parse_function(is_async=True)
        elif tok.type == TokenType.FUNCTION:
            return self._parse_function(is_async=False)
        elif tok.type == TokenType.RETURN:
            stmt = self._parse_return()
        elif tok.type == TokenType.STOP:
            self._advance()
            stmt = StopStmt(line=tok.line, column=tok.column)
        elif tok.type == TokenType.SKIP:
            self._advance()
            stmt = SkipStmt(line=tok.line, column=tok.column)
        elif tok.type == TokenType.IMPORT:
            stmt = self._parse_import()
        elif tok.type == TokenType.TRY:
            return self._parse_try()
        elif tok.type == TokenType.FAIL:
            stmt = self._parse_fail()
        else:
            expr = self._parse_expr()
            stmt = ExprStmt(expression=expr, line=expr.line, column=expr.column)

        self._expect_statement_end()
        return stmt

    def _parse_show(self) -> ShowStmt:
        tok = self._advance()  # Consume 'show'
        if self._check(TokenType.NEWLINE, TokenType.EOF):
            self._raise(
                tok,
                "Expected a value after 'show'.",
                suggestion='Provide something to display, for example: show "Hello"',
            )

        expressions = [self._parse_expr()]
        while self._match(TokenType.COMMA):
            expressions.append(self._parse_expr())
        return ShowStmt(expressions=expressions, line=tok.line, column=tok.column)

    def _parse_set(self) -> SetStmt:
        tok = self._advance()  # Consume 'set' or 'let'
        keyword = tok.lexeme
        if not self._check(TokenType.IDENTIFIER):
            self._raise(
                self._peek(),
                f"Expected a variable name after '{keyword}'.",
                suggestion=f'Example: {"let name as text = \"Javed\"" if keyword == "let" else "set name to \"Javed\""}',
            )

        target: Identifier | IndexExpr | MemberExpr = Identifier(
            name=self._advance().value,
            line=self._previous().line,
            column=self._previous().column,
        )

        # Allow subscript/attribute assignment targets: set items[0] to 1 / set person.age to 20
        while True:
            if self._match(TokenType.LBRACKET):
                idx = self._parse_expr()
                self._expect(
                    TokenType.RBRACKET,
                    "Expected ']' after index expression.",
                    "Close the list or dictionary index with ']'.",
                )
                target = IndexExpr(target=target, index=idx, line=target.line, column=target.column)
            elif self._match(TokenType.DOT):
                field = self._expect_member_name(
                    "Expected a field name after '.'.",
                    "Write a valid property name such as: set person.age to 20",
                )
                target = MemberExpr(target=target, name=field.lexeme, line=target.line, column=target.column)
            else:
                break

        type_annotation: str | None = None
        if self._match(TokenType.AS):
            if not isinstance(target, Identifier):
                self._raise(
                    self._previous(),
                    "Type annotations can only be placed on variable names.",
                    suggestion="Example: let age as number = 16",
                )
            type_tok = self._expect_type_name(
                "Expected a type name after 'as'.",
                "Supported types: text, number, decimal, bool, list, dict, none, any.",
            )
            type_annotation = type_tok.lexeme

        if keyword == "set":
            if self._check(TokenType.ASSIGN_SIGN):
                self._raise(
                    self._peek(),
                    "Use 'to' instead of '=' in a 'set' statement.",
                    suggestion="Example: set age to 16  (or use: let age = 16)",
                )
            self._expect(
                TokenType.TO,
                "Expected 'to' in 'set' statement.",
                'Write variable assignments as: set name to "value"',
            )
        else:
            if not self._match(TokenType.ASSIGN_SIGN, TokenType.TO):
                self._raise(
                    self._peek(),
                    "Expected '=' in 'let' statement.",
                    suggestion='Example: let name as text = "Javed"',
                )

        if self._check(TokenType.NEWLINE, TokenType.EOF):
            self._raise(
                self._peek(),
                "Expected a value in assignment.",
                suggestion="Provide an expression to assign, for example: let age = 16",
            )

        value = self._parse_expr()
        return SetStmt(
            target=target,
            value=value,
            type_annotation=type_annotation,
            keyword=keyword,
            line=tok.line,
            column=tok.column,
        )

    def _parse_if(self) -> IfStmt:
        tok = self._advance()  # Consume 'if'
        if self._check(TokenType.NEWLINE, TokenType.EOF):
            self._raise(
                tok,
                "Expected a condition after 'if'.",
                suggestion="Example: if age is above 18",
            )

        condition = self._parse_expr()
        self._skip_optional_colon_hint("if")
        self._expect_block_start("if")
        then_body = self._parse_block({TokenType.ELSE, TokenType.END}, "if")

        elif_branches: list[ElseIfBranch] = []
        else_body: list[Statement] = []

        while self._match(TokenType.ELSE):
            else_tok = self._previous()
            if self._match(TokenType.IF):
                if_tok = self._previous()
                if self._check(TokenType.NEWLINE, TokenType.EOF):
                    self._raise(
                        if_tok,
                        "Expected a condition after 'else if'.",
                        suggestion="Example: else if age is above 12",
                    )
                elif_cond = self._parse_expr()
                self._skip_optional_colon_hint("else if")
                self._expect_block_start("else if")
                elif_body = self._parse_block({TokenType.ELSE, TokenType.END}, "else if")
                elif_branches.append(
                    ElseIfBranch(
                        condition=elif_cond,
                        body=elif_body,
                        line=else_tok.line,
                        column=else_tok.column,
                    )
                )
            else:
                self._skip_optional_colon_hint("else")
                self._expect_block_start("else")
                else_body = self._parse_block({TokenType.END}, "else")
                break

        self._expect(
            TokenType.END,
            "Missing 'end' to close 'if' block.",
            "Add 'end' on a new line after the 'if' block.",
        )
        self._expect_statement_end()

        return IfStmt(
            condition=condition,
            then_body=then_body,
            elif_branches=elif_branches,
            else_body=else_body,
            line=tok.line,
            column=tok.column,
        )

    def _parse_repeat(self) -> RepeatStmt:
        tok = self._advance()  # Consume 'repeat'
        if self._check(TokenType.NEWLINE, TokenType.EOF):
            self._raise(
                tok,
                "Expected a number after 'repeat'.",
                suggestion="Example: repeat 5 times",
            )

        count = self._parse_expr()
        # Optional 'times' / 'time' word for natural English syntax
        if self._check(TokenType.IDENTIFIER) and self._peek().value in ("times", "time"):
            self._advance()

        self._skip_optional_colon_hint("repeat")
        self._expect_block_start("repeat")
        body = self._parse_block({TokenType.END}, "repeat")

        self._expect(
            TokenType.END,
            "Missing 'end' to close 'repeat' loop.",
            "Add 'end' on a new line after the loop body.",
        )
        self._expect_statement_end()
        return RepeatStmt(count=count, body=body, line=tok.line, column=tok.column)

    def _parse_while(self) -> WhileStmt:
        tok = self._advance()  # Consume 'while'
        if self._check(TokenType.NEWLINE, TokenType.EOF):
            self._raise(
                tok,
                "Expected a condition after 'while'.",
                suggestion="Example: while count is below 5",
            )

        condition = self._parse_expr()
        self._skip_optional_colon_hint("while")
        self._expect_block_start("while")
        body = self._parse_block({TokenType.END}, "while")

        self._expect(
            TokenType.END,
            "Missing 'end' to close 'while' loop.",
            "Add 'end' on a new line after the loop body.",
        )
        self._expect_statement_end()
        return WhileStmt(condition=condition, body=body, line=tok.line, column=tok.column)

    def _parse_for(self) -> ForEachStmt:
        tok = self._advance()  # Consume 'for'
        # Optional 'each' keyword: `for each item in list` or `for item in list`
        if self._check(TokenType.IDENTIFIER) and self._peek().value == "each":
            self._advance()

        var_tok = self._expect(
            TokenType.IDENTIFIER,
            "Expected a loop variable name in 'for' loop.",
            "Example: for each item in items",
        )
        self._expect(
            TokenType.IN,
            "Expected 'in' in 'for' loop.",
            "Example: for each item in items",
        )
        iterable = self._parse_expr()
        self._skip_optional_colon_hint("for")
        self._expect_block_start("for")
        body = self._parse_block({TokenType.END}, "for")

        self._expect(
            TokenType.END,
            "Missing 'end' to close 'for' loop.",
            "Add 'end' on a new line after the loop body.",
        )
        self._expect_statement_end()
        return ForEachStmt(variable=var_tok.value, iterable=iterable, body=body, line=tok.line, column=tok.column)

    def _parse_function(self, *, is_async: bool = False) -> FunctionStmt:
        tok = self._advance()  # Consume 'function'
        name_tok = self._expect(
            TokenType.IDENTIFIER,
            "Expected a function name after 'function'.",
            "Example: function greet with name",
        )

        params: list[str] = []
        param_types: dict[str, str] = {}
        use_parens = False

        if self._match(TokenType.WITH):
            self._parse_typed_param(params, param_types)
            while self._match(TokenType.COMMA):
                self._parse_typed_param(params, param_types)
        elif self._match(TokenType.LPAREN):
            use_parens = True
            if not self._check(TokenType.RPAREN):
                self._parse_typed_param(params, param_types)
                while self._match(TokenType.COMMA):
                    self._parse_typed_param(params, param_types)
            self._expect(
                TokenType.RPAREN,
                "Expected ')' after function parameters.",
                "Close the parameter list with ')'.",
            )

        return_type: str | None = None
        if self._match(TokenType.ARROW):
            ret_tok = self._expect_type_name(
                "Expected a return type name after '->'.",
                "Example: function add(a as number, b as number) -> number",
            )
            return_type = ret_tok.lexeme

        self._skip_optional_colon_hint("function")
        self._expect_block_start("function")
        body = self._parse_block({TokenType.END}, "function")

        self._expect(
            TokenType.END,
            f"Missing 'end' to close function '{name_tok.value}'.",
            "Add 'end' on a new line at the end of the function.",
        )
        self._expect_statement_end()
        return FunctionStmt(
            name=name_tok.value,
            params=params,
            body=body,
            param_types=param_types or None,
            return_type=return_type,
            use_parens=use_parens,
            is_async=is_async,
            line=tok.line,
            column=tok.column,
        )

    def _parse_typed_param(self, params: list[str], param_types: dict[str, str]) -> None:
        param_tok = self._expect(
            TokenType.IDENTIFIER,
            "Expected a parameter name.",
            "Example: function add(a as number, b as number) -> number",
        )
        params.append(param_tok.value)
        if self._match(TokenType.AS):
            type_tok = self._expect_type_name(
                f"Expected a type name after 'as' for parameter '{param_tok.value}'.",
                "Supported types: text, number, decimal, bool, list, dict, none, any.",
            )
            param_types[param_tok.value] = type_tok.lexeme

    def _parse_test(self) -> TestStmt:
        tok = self._advance()  # Consume 'test'
        name_tok = self._expect(
            TokenType.STRING,
            "Expected a test name string after 'test'.",
            'Example: test "addition works"',
        )
        self._skip_optional_colon_hint("test")
        self._expect_block_start("test")
        body = self._parse_block({TokenType.END}, "test")
        self._expect(
            TokenType.END,
            f"Missing 'end' to close test '{name_tok.value}'.",
            "Add 'end' on a new line at the end of the test block.",
        )
        self._expect_statement_end()
        return TestStmt(name=name_tok.value, body=body, line=tok.line, column=tok.column)

    _EXPECT_MATCHERS: frozenset[str] = frozenset(
        {
            "to_equal",
            "to_not_equal",
            "to_be",
            "to_contain",
            "to_be_above",
            "to_be_below",
            "to_be_true",
            "to_be_false",
            "to_be_none",
            "to_be_nothing",
        }
    )

    def _looks_like_expect(self) -> bool:
        """Look ahead on the current line to distinguish `expect ... <matcher>` from variable usage."""
        idx = self.pos + 1
        depth = 0
        while idx < len(self.tokens):
            t = self.tokens[idx]
            if t.type in (TokenType.NEWLINE, TokenType.EOF):
                return False
            if t.type in (TokenType.LPAREN, TokenType.LBRACKET, TokenType.LBRACE):
                depth += 1
            elif t.type in (TokenType.RPAREN, TokenType.RBRACKET, TokenType.RBRACE):
                depth = max(0, depth - 1)
            elif depth == 0 and t.type == TokenType.IDENTIFIER and t.value in self._EXPECT_MATCHERS:
                return True
            idx += 1
        return False

    def _parse_expect(self) -> ExpectStmt:
        tok = self._advance()  # Consume 'expect'
        actual = self._parse_expr()
        matcher_tok = self._peek()
        if matcher_tok.type != TokenType.IDENTIFIER or matcher_tok.value not in self._EXPECT_MATCHERS:
            self._raise(
                matcher_tok,
                f"Expected an assertion matcher after 'expect' expression, got {matcher_tok.lexeme or 'end of line'!r}.",
                suggestion="Use one of: to_equal, to_not_equal, to_be, to_contain, to_be_above, to_be_below, to_be_true, to_be_false, to_be_none.",
            )
        self._advance()
        matcher = matcher_tok.value
        expected: Expr | None = None
        if matcher not in ("to_be_true", "to_be_false", "to_be_none", "to_be_nothing"):
            if self._check(TokenType.NEWLINE, TokenType.EOF):
                self._raise(
                    matcher_tok,
                    f"Expected a value after '{matcher}'.",
                    suggestion=f"Example: expect result {matcher} 15",
                )
            expected = self._parse_expr()
        return ExpectStmt(actual=actual, matcher=matcher, expected=expected, line=tok.line, column=tok.column)

    def _parse_return(self) -> ReturnStmt:
        tok = self._advance()  # Consume 'return'
        if self._check(TokenType.NEWLINE, TokenType.EOF, TokenType.END, TokenType.ELSE):
            return ReturnStmt(value=None, line=tok.line, column=tok.column)
        value = self._parse_expr()
        return ReturnStmt(value=value, line=tok.line, column=tok.column)

    def _parse_import(self) -> ImportStmt:
        tok = self._advance()  # Consume 'import'
        if self._check(TokenType.STRING):
            path_tok = self._advance()
            target = path_tok.value
            is_path = True
        elif self._check(TokenType.IDENTIFIER):
            name_tok = self._advance()
            target = name_tok.value
            is_path = False
        else:
            self._raise(
                self._peek(),
                "Expected a module name or file path after 'import'.",
                suggestion='Example: import math   or   import "utils.jav"',
            )

        alias: str | None = None
        if self._match(TokenType.AS):
            alias = self._expect(
                TokenType.IDENTIFIER,
                "Expected an alias name after 'as'.",
                "Example: import math as m",
            ).value

        return ImportStmt(target=target, is_path=is_path, alias=alias, line=tok.line, column=tok.column)

    def _parse_try(self) -> TryStmt:
        tok = self._advance()  # Consume 'try'
        self._skip_optional_colon_hint("try")
        self._expect_block_start("try")
        try_body = self._parse_block({TokenType.CATCH, TokenType.END}, "try")

        self._expect(
            TokenType.CATCH,
            "Expected 'catch' after 'try' block.",
            "Handle errors using: try ... catch err ... end",
        )

        error_name: str | None = None
        if self._check(TokenType.IDENTIFIER):
            error_name = self._advance().value

        self._skip_optional_colon_hint("catch")
        self._expect_block_start("catch")
        catch_body = self._parse_block({TokenType.END}, "catch")

        self._expect(
            TokenType.END,
            "Missing 'end' to close 'try/catch' block.",
            "Add 'end' on a new line after the 'catch' block.",
        )
        self._expect_statement_end()
        return TryStmt(
            try_body=try_body,
            error_name=error_name,
            catch_body=catch_body,
            line=tok.line,
            column=tok.column,
        )

    def _parse_fail(self) -> FailStmt:
        tok = self._advance()  # Consume 'fail'
        if self._check(TokenType.NEWLINE, TokenType.EOF):
            self._raise(
                tok,
                "Expected an error message after 'fail'.",
                suggestion='Example: fail "Invalid input"',
            )
        message = self._parse_expr()
        return FailStmt(message=message, line=tok.line, column=tok.column)

    def _parse_block(self, terminators: set[TokenType], owner: str) -> list[Statement]:
        statements: list[Statement] = []
        self._skip_newlines()

        while not self._is_at_end() and self._peek().type not in terminators:
            statements.append(self._parse_statement())
            self._skip_newlines()

        if self._is_at_end():
            self._raise(
                self._previous(),
                f"Unclosed '{owner}' block: reached end of file before 'end'.",
                suggestion=f"Add 'end' on a new line to close the '{owner}' block.",
            )
        return statements

    # ------------------------------------------------------------------
    # Expressions (precedence climbing from lowest to highest)
    # ------------------------------------------------------------------

    def _parse_expr(self) -> Expr:
        return self._parse_or()

    def _parse_or(self) -> Expr:
        expr = self._parse_and()
        while self._match(TokenType.OR):
            op_tok = self._previous()
            right = self._parse_and()
            expr = BinaryExpr(left=expr, operator="or", right=right, line=op_tok.line, column=op_tok.column)
        return expr

    def _parse_and(self) -> Expr:
        expr = self._parse_not()
        while self._match(TokenType.AND):
            op_tok = self._previous()
            right = self._parse_not()
            expr = BinaryExpr(left=expr, operator="and", right=right, line=op_tok.line, column=op_tok.column)
        return expr

    def _parse_not(self) -> Expr:
        if self._match(TokenType.NOT):
            op_tok = self._previous()
            operand = self._parse_not()
            return UnaryExpr(operator="not", operand=operand, line=op_tok.line, column=op_tok.column)
        return self._parse_comparison()

    def _parse_comparison(self) -> Expr:
        expr = self._parse_additive()
        while True:
            comp = self._match_comparison_operator()
            if comp is None:
                break
            op_name, op_tok = comp
            right = self._parse_additive()
            expr = BinaryExpr(left=expr, operator=op_name, right=right, line=op_tok.line, column=op_tok.column)
        return expr

    def _match_comparison_operator(self) -> tuple[str, Token] | None:
        tok = self._peek()

        # Symbol operators
        symbol_map = {
            TokenType.EQ: "==",
            TokenType.NEQ: "!=",
            TokenType.LT: "<",
            TokenType.LTE: "<=",
            TokenType.GT: ">",
            TokenType.GTE: ">=",
            TokenType.EQUALS: "==",
            TokenType.CONTAINS: "contains",
            TokenType.IN: "in",
        }
        if tok.type in symbol_map:
            self._advance()
            return symbol_map[tok.type], tok

        if tok.type == TokenType.ASSIGN_SIGN:
            self._raise(
                tok,
                "Unexpected '=' in expression.",
                suggestion="Use 'is equal to' (or '==') to compare values, or 'set name to value' to assign.",
            )

        # `not in`
        if tok.type == TokenType.NOT and self._peek(1).type == TokenType.IN:
            self._advance()
            self._advance()
            return "not_in", tok

        # Natural English multi-word operators starting with `is`
        if tok.type == TokenType.IS:
            self._advance()
            negated = False
            if self._match(TokenType.NOT):
                negated = True

            word = self._peek_word()
            if word == "above":
                self._advance()
                if self._match_or_equal_to():
                    return ("<" if negated else ">="), tok
                return ("<=" if negated else ">"), tok

            if word == "below":
                self._advance()
                if self._match_or_equal_to():
                    return (">" if negated else "<="), tok
                return (">=" if negated else "<"), tok

            if word == "greater":
                self._advance()
                self._match_word("than")
                if self._match_or_equal_to():
                    return ("<" if negated else ">="), tok
                return ("<=" if negated else ">"), tok

            if word == "less":
                self._advance()
                self._match_word("than")
                if self._match_or_equal_to():
                    return (">" if negated else "<="), tok
                return (">=" if negated else "<"), tok

            if word == "equal":
                self._advance()
                self._match(TokenType.TO)
                return ("!=" if negated else "=="), tok

            if word == "at":
                if self._peek_word(1) == "least":
                    self._advance()
                    self._advance()
                    return ("<" if negated else ">="), tok
                if self._peek_word(1) == "most":
                    self._advance()
                    self._advance()
                    return (">" if negated else "<="), tok

            return ("!=" if negated else "=="), tok

        return None

    def _parse_additive(self) -> Expr:
        expr = self._parse_multiplicative()
        while self._match(TokenType.PLUS, TokenType.MINUS):
            op_tok = self._previous()
            op = "+" if op_tok.type == TokenType.PLUS else "-"
            right = self._parse_multiplicative()
            expr = BinaryExpr(left=expr, operator=op, right=right, line=op_tok.line, column=op_tok.column)
        return expr

    def _parse_multiplicative(self) -> Expr:
        expr = self._parse_unary()
        while self._match(TokenType.STAR, TokenType.SLASH, TokenType.PERCENT):
            op_tok = self._previous()
            op = {TokenType.STAR: "*", TokenType.SLASH: "/", TokenType.PERCENT: "%"}[op_tok.type]
            right = self._parse_unary()
            expr = BinaryExpr(left=expr, operator=op, right=right, line=op_tok.line, column=op_tok.column)
        return expr

    def _parse_unary(self) -> Expr:
        if self._match(TokenType.MINUS):
            op_tok = self._previous()
            operand = self._parse_unary()
            return UnaryExpr(operator="-", operand=operand, line=op_tok.line, column=op_tok.column)
        if self._match(TokenType.AWAIT):
            await_tok = self._previous()
            operand = self._parse_unary()
            return AwaitExpr(operand=operand, line=await_tok.line, column=await_tok.column)
        return self._parse_power()

    def _parse_power(self) -> Expr:
        base = self._parse_call_with()
        if self._match(TokenType.POWER):
            op_tok = self._previous()
            exponent = self._parse_unary()  # Right-associative: 2 ** 3 ** 2 == 512
            return BinaryExpr(left=base, operator="**", right=exponent, line=op_tok.line, column=op_tok.column)
        return base

    def _parse_call_with(self) -> Expr:
        if self._match(TokenType.CALL):
            call_tok = self._previous()
            callee = self._parse_postfix()
            args: list[Expr] = []
            if self._match(TokenType.WITH):
                args = self._parse_arg_list()
            return CallExpr(callee=callee, arguments=args, line=call_tok.line, column=call_tok.column)

        expr = self._parse_postfix()
        if self._match(TokenType.WITH):
            with_tok = self._previous()
            args = self._parse_arg_list()
            return CallExpr(callee=expr, arguments=args, line=with_tok.line, column=with_tok.column)
        return expr

    def _parse_arg_list(self) -> list[Expr]:
        if self._check(TokenType.NEWLINE, TokenType.EOF, TokenType.RPAREN):
            self._raise(
                self._previous(),
                "Expected at least one argument after 'with'.",
                suggestion='Example: greet with "Javed"',
            )
        args = [self._parse_expr()]
        while self._match(TokenType.COMMA):
            args.append(self._parse_expr())
        return args

    def _parse_postfix(self) -> Expr:
        expr = self._parse_primary()
        while True:
            if self._match(TokenType.LPAREN):
                lparen = self._previous()
                args: list[Expr] = []
                self._skip_newlines()
                if not self._check(TokenType.RPAREN):
                    args.append(self._parse_expr())
                    self._skip_newlines()
                    while self._match(TokenType.COMMA):
                        self._skip_newlines()
                        if self._check(TokenType.RPAREN):
                            break
                        args.append(self._parse_expr())
                        self._skip_newlines()
                self._expect(
                    TokenType.RPAREN,
                    "Expected ')' after function arguments.",
                    "Close the function call with ')'.",
                )
                expr = CallExpr(callee=expr, arguments=args, line=lparen.line, column=lparen.column)
            elif self._match(TokenType.LBRACKET):
                lbracket = self._previous()
                index = self._parse_expr()
                self._expect(
                    TokenType.RBRACKET,
                    "Expected ']' after index.",
                    "Close the subscript expression with ']'.",
                )
                expr = IndexExpr(target=expr, index=index, line=lbracket.line, column=lbracket.column)
            elif self._match(TokenType.DOT):
                dot = self._previous()
                name_tok = self._expect_member_name(
                    "Expected a property or function name after '.'.",
                    "Example: person.name  or  math.sqrt with 16",
                )
                expr = MemberExpr(target=expr, name=name_tok.lexeme, line=dot.line, column=dot.column)
            else:
                break
        return expr

    def _parse_primary(self) -> Expr:
        tok = self._peek()

        if tok.type in (TokenType.NUMBER, TokenType.STRING, TokenType.TRUE, TokenType.FALSE, TokenType.NOTHING):
            self._advance()
            return LiteralExpr(value=tok.value, line=tok.line, column=tok.column)

        if tok.type == TokenType.IDENTIFIER:
            self._advance()
            return Identifier(name=tok.value, line=tok.line, column=tok.column)

        if tok.type == TokenType.LPAREN:
            self._advance()
            self._skip_newlines()
            expr = self._parse_expr()
            self._skip_newlines()
            self._expect(
                TokenType.RPAREN,
                "Expected ')' to close grouped expression.",
                "Add a matching ')' around the expression.",
            )
            return expr

        if tok.type == TokenType.LBRACKET:
            return self._parse_list_literal()

        if tok.type == TokenType.LBRACE:
            return self._parse_dict_literal()

        self._raise(
            tok,
            f"Unexpected token: {tok.lexeme or 'end of file'!r}",
            suggestion="Check your syntax for a missing value, quote, or operator.",
        )

    def _parse_list_literal(self) -> ListExpr:
        tok = self._advance()  # Consume '['
        elements: list[Expr] = []
        self._skip_newlines()

        if not self._check(TokenType.RBRACKET):
            elements.append(self._parse_expr())
            self._skip_newlines()
            while self._match(TokenType.COMMA):
                self._skip_newlines()
                if self._check(TokenType.RBRACKET):
                    break
                elements.append(self._parse_expr())
                self._skip_newlines()

        self._expect(
            TokenType.RBRACKET,
            "Expected ']' to close list.",
            "Example: set fruits to [\"apple\", \"banana\"]",
        )
        return ListExpr(elements=elements, line=tok.line, column=tok.column)

    def _parse_dict_literal(self) -> DictExpr:
        tok = self._advance()  # Consume '{'
        entries: list[DictEntry] = []
        self._skip_newlines()

        if not self._check(TokenType.RBRACE):
            entries.append(self._parse_dict_entry())
            self._skip_newlines()
            while self._match(TokenType.COMMA):
                self._skip_newlines()
                if self._check(TokenType.RBRACE):
                    break
                entries.append(self._parse_dict_entry())
                self._skip_newlines()

        self._expect(
            TokenType.RBRACE,
            "Expected '}' to close dictionary.",
            'Example: set person to {name: "Javed", age: 16}',
        )
        return DictExpr(entries=entries, line=tok.line, column=tok.column)

    def _parse_dict_entry(self) -> DictEntry:
        key_tok = self._peek()
        if key_tok.type == TokenType.IDENTIFIER:
            self._advance()
            key_expr: Expr = LiteralExpr(value=key_tok.value, line=key_tok.line, column=key_tok.column)
        elif key_tok.type in (TokenType.STRING, TokenType.NUMBER):
            self._advance()
            key_expr = LiteralExpr(value=key_tok.value, line=key_tok.line, column=key_tok.column)
        elif key_tok.type not in (TokenType.EOF, TokenType.NEWLINE) and key_tok.lexeme.isidentifier():
            self._advance()
            key_expr = LiteralExpr(value=key_tok.lexeme, line=key_tok.line, column=key_tok.column)
        else:
            self._raise(
                key_tok,
                "Expected a dictionary key (name, string, or number).",
                suggestion='Example: {name: "Javed", age: 16}',
            )

        self._expect(
            TokenType.COLON,
            "Expected ':' between dictionary key and value.",
            'Example: {name: "Javed", age: 16}',
        )
        self._skip_newlines()
        val_expr = self._parse_expr()
        return DictEntry(key=key_expr, value=val_expr)

    # ------------------------------------------------------------------
    # Token navigation helpers
    # ------------------------------------------------------------------

    def _is_at_end(self) -> bool:
        return self._peek().type == TokenType.EOF

    def _peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def _peek_word(self, offset: int = 0) -> str | None:
        tok = self._peek(offset)
        if tok.type == TokenType.IDENTIFIER and isinstance(tok.value, str):
            return tok.value
        return None

    def _match_word(self, word: str) -> bool:
        if self._peek_word() == word:
            self._advance()
            return True
        return False

    def _match_or_equal_to(self) -> bool:
        """Consume 'or equal to' only when the full phrase is present (never steal 'or <expr>')."""
        if (
            self._peek(0).type == TokenType.OR
            and self._peek_word(1) == "equal"
            and self._peek(2).type == TokenType.TO
        ):
            self._advance()
            self._advance()
            self._advance()
            return True
        return False

    def _previous(self) -> Token:
        return self.tokens[max(0, self.pos - 1)]

    def _advance(self) -> Token:
        tok = self._peek()
        if tok.type != TokenType.EOF:
            self.pos += 1
        return tok

    def _check(self, *types: TokenType) -> bool:
        return self._peek().type in types

    def _match(self, *types: TokenType) -> bool:
        if self._check(*types):
            self._advance()
            return True
        return False

    def _expect(self, token_type: TokenType, message: str, suggestion: str) -> Token:
        if self._check(token_type):
            return self._advance()
        self._raise(self._peek(), message, suggestion=suggestion)

    def _expect_member_name(self, message: str, suggestion: str) -> Token:
        tok = self._peek()
        if tok.type not in (TokenType.EOF, TokenType.NEWLINE, TokenType.STRING) and tok.lexeme.isidentifier():
            return self._advance()
        self._raise(tok, message, suggestion=suggestion)

    def _expect_type_name(self, message: str, suggestion: str) -> Token:
        """Accept identifier or type-keyword tokens like `nothing` after `as` / `->`."""
        tok = self._peek()
        if tok.type == TokenType.NOTHING or (
            tok.type not in (TokenType.EOF, TokenType.NEWLINE, TokenType.STRING) and tok.lexeme.isidentifier()
        ):
            return self._advance()
        self._raise(tok, message, suggestion=suggestion)

    def _skip_newlines(self) -> None:
        while self._match(TokenType.NEWLINE):
            pass

    def _expect_statement_end(self) -> None:
        if self._check(TokenType.NEWLINE, TokenType.EOF):
            self._skip_newlines()
            return
        tok = self._peek()
        self._raise(
            tok,
            f"Unexpected token at end of statement: {tok.lexeme!r}",
            suggestion="Place each statement on its own line.",
        )

    def _expect_block_start(self, owner: str) -> None:
        if self._check(TokenType.NEWLINE):
            self._skip_newlines()
            return
        self._raise(
            self._peek(),
            f"Expected a new line after '{owner}' header.",
            suggestion=f"Put the body of the '{owner}' block on the next line.",
        )

    def _skip_optional_colon_hint(self, owner: str) -> None:
        if self._check(TokenType.COLON):
            self._raise(
                self._peek(),
                f"JAV does not use ':' after '{owner}'.",
                suggestion=f"Remove the colon ':' at the end of the '{owner}' line.",
            )

    def _raise(self, token: Token, message: str, *, suggestion: str) -> None:
        source_line = (
            self.source_lines[token.line - 1]
            if 1 <= token.line <= len(self.source_lines)
            else None
        )
        raise JavParseError(
            message,
            filename=self.filename,
            line=token.line,
            column=token.column,
            suggestion=suggestion,
            source_line=source_line,
        )
