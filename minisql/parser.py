from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


class ParseError(Exception):
    pass


KEYWORDS = {
    "AND", "AS", "ASC", "BEGIN", "BY", "COMMIT", "CREATE", "DELETE", "DESC",
    "DROP", "FROM", "INSERT", "INTO", "INNER", "IS", "JOIN", "KEY", "LIMIT",
    "NOT", "NULL", "ON", "OR", "ORDER", "PRIMARY", "ROLLBACK", "SELECT",
    "SET", "TABLE", "TRUE", "UNIQUE", "UPDATE", "VALUES", "WHERE", "FALSE",
}


TOKEN_RE = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<number>-?\d+(?:\.\d+)?)
  | (?P<string>'(?:''|[^'])*'|"(?:\\"|[^"])*")
  | (?P<op><>|!=|<=|>=|[(),;.*=<>])
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Token:
    kind: str
    value: Any
    raw: str


@dataclass
class ColumnDef:
    name: str
    type: str
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: Any = None


@dataclass
class CreateTable:
    name: str
    columns: list[ColumnDef]


@dataclass
class DropTable:
    name: str


@dataclass
class Insert:
    table: str
    columns: list[str] | None
    rows: list[list[Any]]


@dataclass
class SelectItem:
    expr: Any
    alias: str | None = None


@dataclass
class TableRef:
    name: str
    alias: str | None = None


@dataclass
class Join:
    table: TableRef
    on: Any


@dataclass
class Select:
    items: list[SelectItem]
    table: TableRef
    joins: list[Join]
    where: Any | None = None
    order_by: list[tuple[Any, str]] | None = None
    limit: int | None = None


@dataclass
class Update:
    table: str
    assignments: dict[str, Any]
    where: Any | None = None


@dataclass
class Delete:
    table: str
    where: Any | None = None


@dataclass
class Transaction:
    action: str


class Parser:
    def __init__(self, sql: str):
        self.tokens = tokenize(sql)
        self.pos = 0

    def parse_all(self) -> list[Any]:
        statements: list[Any] = []
        while not self.at_end():
            if self.match(";"):
                continue
            statements.append(self.statement())
            self.match(";")
        return statements

    def statement(self) -> Any:
        if self.match_keyword("CREATE"):
            return self.create_table()
        if self.match_keyword("DROP"):
            self.expect_keyword("TABLE")
            return DropTable(self.expect_ident())
        if self.match_keyword("INSERT"):
            return self.insert()
        if self.match_keyword("SELECT"):
            return self.select()
        if self.match_keyword("UPDATE"):
            return self.update()
        if self.match_keyword("DELETE"):
            return self.delete()
        if self.match_keyword("BEGIN"):
            return Transaction("BEGIN")
        if self.match_keyword("COMMIT"):
            return Transaction("COMMIT")
        if self.match_keyword("ROLLBACK"):
            return Transaction("ROLLBACK")
        raise self.error("expected a SQL statement")

    def create_table(self) -> CreateTable:
        self.expect_keyword("TABLE")
        name = self.expect_ident()
        self.expect("(")
        columns: list[ColumnDef] = []
        while True:
            col_name = self.expect_ident()
            col_type = self.expect_ident().upper()
            primary_key = not_null = unique = False
            while self.peek_keyword("PRIMARY") or self.peek_keyword("NOT") or self.peek_keyword("UNIQUE"):
                if self.match_keyword("PRIMARY"):
                    self.expect_keyword("KEY")
                    primary_key = True
                    not_null = True
                    unique = True
                elif self.match_keyword("NOT"):
                    self.expect_keyword("NULL")
                    not_null = True
                elif self.match_keyword("UNIQUE"):
                    unique = True
            columns.append(ColumnDef(col_name, col_type, primary_key, not_null, unique))
            if self.match(")"):
                break
            self.expect(",")
        return CreateTable(name, columns)

    def insert(self) -> Insert:
        self.expect_keyword("INTO")
        table = self.expect_ident()
        columns = None
        if self.match("("):
            columns = []
            while True:
                columns.append(self.expect_ident())
                if self.match(")"):
                    break
                self.expect(",")
        self.expect_keyword("VALUES")
        rows: list[list[Any]] = []
        while True:
            self.expect("(")
            values: list[Any] = []
            while True:
                values.append(self.expression())
                if self.match(")"):
                    break
                self.expect(",")
            rows.append(values)
            if not self.match(","):
                break
        return Insert(table, columns, rows)

    def select(self) -> Select:
        items: list[SelectItem] = []
        while True:
            expr = "*" if self.match("*") else self.expression()
            alias = None
            if self.match_keyword("AS"):
                alias = self.expect_ident()
            elif self.peek_ident() and not self.peek_keyword("FROM") and not self.peek_keyword("WHERE"):
                alias = self.expect_ident()
            items.append(SelectItem(expr, alias))
            if not self.match(","):
                break
        self.expect_keyword("FROM")
        table = self.table_ref()
        joins: list[Join] = []
        while self.peek_keyword("JOIN") or self.peek_keyword("INNER"):
            self.match_keyword("INNER")
            self.expect_keyword("JOIN")
            join_table = self.table_ref()
            self.expect_keyword("ON")
            joins.append(Join(join_table, self.expression()))
        where = None
        order_by = None
        limit = None
        if self.match_keyword("WHERE"):
            where = self.expression()
        if self.match_keyword("ORDER"):
            self.expect_keyword("BY")
            order_by = []
            while True:
                expr = self.expression()
                direction = "ASC"
                if self.match_keyword("ASC"):
                    direction = "ASC"
                elif self.match_keyword("DESC"):
                    direction = "DESC"
                order_by.append((expr, direction))
                if not self.match(","):
                    break
        if self.match_keyword("LIMIT"):
            limit_token = self.advance()
            if limit_token.kind != "number" or not isinstance(limit_token.value, int) or limit_token.value < 0:
                raise self.error("LIMIT expects a non-negative integer")
            limit = limit_token.value
        return Select(items, table, joins, where, order_by, limit)

    def table_ref(self) -> TableRef:
        name = self.expect_ident()
        alias = None
        if self.match_keyword("AS"):
            alias = self.expect_ident()
        elif self.peek_ident() and not (
            self.peek_keyword("JOIN") or self.peek_keyword("INNER") or self.peek_keyword("WHERE")
            or self.peek_keyword("ORDER") or self.peek_keyword("LIMIT") or self.peek_keyword("ON")
            or self.peek_value(";")
        ):
            alias = self.expect_ident()
        return TableRef(name, alias)

    def update(self) -> Update:
        table = self.expect_ident()
        self.expect_keyword("SET")
        assignments: dict[str, Any] = {}
        while True:
            column = self.expect_ident()
            self.expect("=")
            assignments[column] = self.expression()
            if not self.match(","):
                break
        where = None
        if self.match_keyword("WHERE"):
            where = self.expression()
        return Update(table, assignments, where)

    def delete(self) -> Delete:
        self.expect_keyword("FROM")
        table = self.expect_ident()
        where = None
        if self.match_keyword("WHERE"):
            where = self.expression()
        return Delete(table, where)

    def expression(self) -> Any:
        return self.or_expr()

    def or_expr(self) -> Any:
        expr = self.and_expr()
        while self.match_keyword("OR"):
            expr = ("OR", expr, self.and_expr())
        return expr

    def and_expr(self) -> Any:
        expr = self.not_expr()
        while self.match_keyword("AND"):
            expr = ("AND", expr, self.not_expr())
        return expr

    def not_expr(self) -> Any:
        if self.match_keyword("NOT"):
            return ("NOT", self.not_expr())
        return self.compare_expr()

    def compare_expr(self) -> Any:
        expr = self.primary()
        if self.match_keyword("IS"):
            negate = self.match_keyword("NOT")
            self.expect_keyword("NULL")
            return ("IS_NOT_NULL" if negate else "IS_NULL", expr)
        if self.peek_value("=") or self.peek_value("!=") or self.peek_value("<>") or self.peek_value("<") or self.peek_value(">") or self.peek_value("<=") or self.peek_value(">="):
            op = self.advance().value
            return (op, expr, self.primary())
        return expr

    def primary(self) -> Any:
        if self.match("("):
            expr = self.expression()
            self.expect(")")
            return expr
        token = self.advance()
        if token.kind in {"number", "string"}:
            return ("LITERAL", token.value)
        if token.kind == "keyword" and token.value == "NULL":
            return ("LITERAL", None)
        if token.kind == "keyword" and token.value in {"TRUE", "FALSE"}:
            return ("LITERAL", token.value == "TRUE")
        if token.kind in {"ident", "keyword"}:
            name = token.raw
            if self.match("."):
                return ("COLUMN", name, self.expect_ident())
            return ("COLUMN", None, name)
        raise self.error("expected expression")

    def expect(self, value: str) -> None:
        if not self.match(value):
            raise self.error(f"expected {value!r}")

    def expect_keyword(self, value: str) -> None:
        if not self.match_keyword(value):
            raise self.error(f"expected keyword {value}")

    def expect_ident(self) -> str:
        token = self.advance()
        if token.kind not in {"ident", "keyword"}:
            raise self.error("expected identifier")
        return token.raw

    def match(self, value: str) -> bool:
        if self.peek_value(value):
            self.pos += 1
            return True
        return False

    def match_keyword(self, value: str) -> bool:
        if self.peek_keyword(value):
            self.pos += 1
            return True
        return False

    def peek_value(self, value: str) -> bool:
        return not self.at_end() and self.tokens[self.pos].value == value

    def peek_keyword(self, value: str) -> bool:
        return not self.at_end() and self.tokens[self.pos].kind == "keyword" and self.tokens[self.pos].value == value

    def peek_ident(self) -> bool:
        return not self.at_end() and self.tokens[self.pos].kind in {"ident", "keyword"}

    def advance(self) -> Token:
        if self.at_end():
            raise self.error("unexpected end of input")
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def at_end(self) -> bool:
        return self.pos >= len(self.tokens)

    def error(self, message: str) -> ParseError:
        near = "end of input" if self.at_end() else self.tokens[self.pos].raw
        return ParseError(f"{message} near {near!r}")


def tokenize(sql: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    while pos < len(sql):
        match = TOKEN_RE.match(sql, pos)
        if not match:
            raise ParseError(f"unexpected character {sql[pos]!r}")
        pos = match.end()
        kind = match.lastgroup or ""
        raw = match.group()
        if kind == "space":
            continue
        if kind == "ident":
            upper = raw.upper()
            if upper in KEYWORDS:
                tokens.append(Token("keyword", upper, raw))
            else:
                tokens.append(Token("ident", raw, raw))
        elif kind == "number":
            value: int | float = float(raw) if "." in raw else int(raw)
            tokens.append(Token("number", value, raw))
        elif kind == "string":
            if raw.startswith("'"):
                value = raw[1:-1].replace("''", "'")
            else:
                value = raw[1:-1].replace('\\"', '"')
            tokens.append(Token("string", value, raw))
        else:
            tokens.append(Token("op", raw.upper(), raw))
    return tokens


def parse(sql: str) -> list[Any]:
    return Parser(sql).parse_all()
