from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Iterable

from . import parser
from .storage import Column, Database, StorageError, Table, load_database, save_database


class MiniSQLError(Exception):
    pass


class ConstraintError(MiniSQLError):
    pass


class QueryResult:
    def __init__(self, columns: list[str], rows: list[tuple[Any, ...]], rowcount: int | None = None):
        self.columns = columns
        self.rows = rows
        self.rowcount = len(rows) if rowcount is None else rowcount

    def __iter__(self):
        return iter(self.rows)

    def __len__(self) -> int:
        return len(self.rows)

    def as_dicts(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columns, row)) for row in self.rows]


class Connection:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        try:
            self.db = load_database(self.path)
        except StorageError as exc:
            raise MiniSQLError(str(exc)) from exc
        self._transaction_backup: Database | None = None
        self._dirty = False

    def execute(self, sql: str) -> QueryResult:
        try:
            statements = parser.parse(sql)
        except parser.ParseError as exc:
            raise MiniSQLError(str(exc)) from exc
        if not statements:
            return QueryResult([], [], 0)
        result = QueryResult([], [], 0)
        for statement in statements:
            result = self._execute_statement(statement)
        return result

    def executescript(self, sql: str) -> list[QueryResult]:
        try:
            statements = parser.parse(sql)
        except parser.ParseError as exc:
            raise MiniSQLError(str(exc)) from exc
        return [self._execute_statement(statement) for statement in statements]

    def commit(self) -> None:
        if self._dirty:
            save_database(self.path, self.db)
            self._dirty = False
        self._transaction_backup = None

    def rollback(self) -> None:
        if self._transaction_backup is not None:
            self.db = self._transaction_backup
            self._transaction_backup = None
        self._dirty = False

    def close(self) -> None:
        self.commit()

    def __enter__(self) -> "Connection":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type:
            self.rollback()
        else:
            self.commit()

    def _execute_statement(self, statement: Any) -> QueryResult:
        try:
            if isinstance(statement, parser.CreateTable):
                return self._create_table(statement)
            if isinstance(statement, parser.DropTable):
                return self._drop_table(statement)
            if isinstance(statement, parser.Insert):
                return self._insert(statement)
            if isinstance(statement, parser.Select):
                return self._select(statement)
            if isinstance(statement, parser.Update):
                return self._update(statement)
            if isinstance(statement, parser.Delete):
                return self._delete(statement)
            if isinstance(statement, parser.Transaction):
                return self._transaction(statement)
        except (parser.ParseError, StorageError) as exc:
            raise MiniSQLError(str(exc)) from exc
        raise MiniSQLError(f"unsupported statement {type(statement).__name__}")

    def _create_table(self, statement: parser.CreateTable) -> QueryResult:
        key = statement.name.lower()
        if key in self.db.tables:
            raise MiniSQLError(f"table {statement.name!r} already exists")
        if not statement.columns:
            raise MiniSQLError("CREATE TABLE requires at least one column")
        seen: set[str] = set()
        primary_keys = 0
        columns: list[Column] = []
        for col in statement.columns:
            folded = col.name.lower()
            if folded in seen:
                raise MiniSQLError(f"duplicate column {col.name!r}")
            seen.add(folded)
            if col.type.upper() not in {"INTEGER", "REAL", "TEXT", "BOOLEAN", "BLOB"}:
                raise MiniSQLError(f"unsupported type {col.type!r}")
            primary_keys += int(col.primary_key)
            columns.append(Column(col.name, col.type.upper(), col.primary_key, col.not_null, col.unique, col.default))
        if primary_keys > 1:
            raise MiniSQLError("only one PRIMARY KEY column is supported")
        self.db.tables[key] = Table(statement.name, columns)
        self._mark_dirty()
        return QueryResult([], [], 0)

    def _drop_table(self, statement: parser.DropTable) -> QueryResult:
        table = self._table(statement.name)
        del self.db.tables[table.name.lower()]
        self._mark_dirty()
        return QueryResult([], [], 0)

    def _insert(self, statement: parser.Insert) -> QueryResult:
        table = self._table(statement.table)
        columns = statement.columns or table.column_names
        self._ensure_columns(table, columns)
        inserted = 0
        for values in statement.rows:
            if len(values) != len(columns):
                raise MiniSQLError("INSERT column count does not match value count")
            row = {column.name: copy.deepcopy(column.default) for column in table.columns}
            for name, expr in zip(columns, values):
                row[table.column(name).name] = self._coerce(table.column(name), self._eval(expr, {}))
            self._validate_row(table, row)
            table.rows.append(row)
            inserted += 1
        self._mark_dirty()
        return QueryResult([], [], inserted)

    def _select(self, statement: parser.Select) -> QueryResult:
        contexts = self._contexts_for(statement.table)
        for join in statement.joins:
            right_contexts = self._contexts_for(join.table)
            joined = []
            for left in contexts:
                for right in right_contexts:
                    merged = {**left, **right}
                    if self._truthy(self._eval(join.on, merged)):
                        joined.append(merged)
            contexts = joined
        if statement.where is not None:
            contexts = [ctx for ctx in contexts if self._truthy(self._eval(statement.where, ctx))]
        if statement.order_by:
            for expr, direction in reversed(statement.order_by):
                contexts.sort(key=lambda ctx: self._sort_value(self._eval(expr, ctx)), reverse=direction == "DESC")
        if statement.limit is not None:
            contexts = contexts[: statement.limit]

        if len(statement.items) == 1 and statement.items[0].expr == "*":
            columns = self._star_columns(contexts)
            rows = [tuple(ctx.get(("__flat__", col)) for col in columns) for ctx in contexts]
            return QueryResult(columns, rows)

        columns: list[str] = []
        rows: list[tuple[Any, ...]] = []
        for item in statement.items:
            columns.append(item.alias or self._expr_name(item.expr))
        for ctx in contexts:
            rows.append(tuple(self._eval(item.expr, ctx) for item in statement.items))
        return QueryResult(columns, rows)

    def _update(self, statement: parser.Update) -> QueryResult:
        table = self._table(statement.table)
        self._ensure_columns(table, statement.assignments.keys())
        updated = 0
        for row in table.rows:
            context = self._row_context(table, row, table.name)
            if statement.where is not None and not self._truthy(self._eval(statement.where, context)):
                continue
            candidate = dict(row)
            assign_context = self._row_context(table, candidate, table.name)
            for name, expr in statement.assignments.items():
                column = table.column(name)
                candidate[column.name] = self._coerce(column, self._eval(expr, assign_context))
            self._validate_row(table, candidate, original=row)
            row.update(candidate)
            updated += 1
        if updated:
            self._mark_dirty()
        return QueryResult([], [], updated)

    def _delete(self, statement: parser.Delete) -> QueryResult:
        table = self._table(statement.table)
        kept = []
        deleted = 0
        for row in table.rows:
            context = self._row_context(table, row, table.name)
            if statement.where is None or self._truthy(self._eval(statement.where, context)):
                deleted += 1
            else:
                kept.append(row)
        table.rows = kept
        if deleted:
            self._mark_dirty()
        return QueryResult([], [], deleted)

    def _transaction(self, statement: parser.Transaction) -> QueryResult:
        if statement.action == "BEGIN":
            if self._transaction_backup is not None:
                raise MiniSQLError("transaction already active")
            self._transaction_backup = copy.deepcopy(self.db)
        elif statement.action == "COMMIT":
            self.commit()
        elif statement.action == "ROLLBACK":
            self.rollback()
        return QueryResult([], [], 0)

    def _mark_dirty(self) -> None:
        self._dirty = True
        if self._transaction_backup is None:
            self.commit()

    def _table(self, name: str) -> Table:
        try:
            return self.db.tables[name.lower()]
        except KeyError as exc:
            raise MiniSQLError(f"unknown table {name!r}") from exc

    def _ensure_columns(self, table: Table, columns: Iterable[str]) -> None:
        valid = {name.lower() for name in table.column_names}
        for column in columns:
            if column.lower() not in valid:
                raise MiniSQLError(f"unknown column {column!r} in table {table.name!r}")

    def _validate_row(self, table: Table, row: dict[str, Any], original: dict[str, Any] | None = None) -> None:
        for column in table.columns:
            value = row.get(column.name)
            if (column.not_null or column.primary_key) and value is None:
                raise ConstraintError(f"column {column.name!r} cannot be NULL")
            if column.unique or column.primary_key:
                for existing in table.rows:
                    if original is not None and existing is original:
                        continue
                    if existing.get(column.name) == value and value is not None:
                        raise ConstraintError(f"duplicate value for unique column {column.name!r}")

    def _coerce(self, column: Column, value: Any) -> Any:
        if value is None:
            return None
        try:
            if column.type == "INTEGER":
                if isinstance(value, bool):
                    return int(value)
                if isinstance(value, int):
                    return value
                if isinstance(value, float) and value.is_integer():
                    return int(value)
                if isinstance(value, str) and value.strip().lstrip("-").isdigit():
                    return int(value)
            elif column.type == "REAL":
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    return float(value)
                if isinstance(value, str):
                    return float(value)
            elif column.type == "TEXT":
                return str(value)
            elif column.type == "BOOLEAN":
                if isinstance(value, bool):
                    return value
                if isinstance(value, int) and value in {0, 1}:
                    return bool(value)
                if isinstance(value, str) and value.lower() in {"true", "false", "1", "0"}:
                    return value.lower() in {"true", "1"}
            elif column.type == "BLOB":
                return value
        except ValueError as exc:
            raise MiniSQLError(f"cannot convert {value!r} to {column.type}") from exc
        raise MiniSQLError(f"cannot convert {value!r} to {column.type}")

    def _contexts_for(self, table_ref: parser.TableRef) -> list[dict[Any, Any]]:
        table = self._table(table_ref.name)
        alias = table_ref.alias or table.name
        return [self._row_context(table, row, alias) for row in table.rows]

    def _row_context(self, table: Table, row: dict[str, Any], alias: str) -> dict[Any, Any]:
        context: dict[Any, Any] = {"__columns__": []}
        for column in table.columns:
            value = row.get(column.name)
            qualified = f"{alias}.{column.name}"
            context[(alias.lower(), column.name.lower())] = value
            context[(table.name.lower(), column.name.lower())] = value
            context[("__flat__", column.name)] = value
            context["__columns__"].append(column.name)
            unqualified = (None, column.name.lower())
            if unqualified in context and context[unqualified] != value:
                context[unqualified] = _Ambiguous
            else:
                context[unqualified] = value
            context[("__display__", column.name.lower())] = qualified
        return context

    def _eval(self, expr: Any, context: dict[Any, Any]) -> Any:
        if isinstance(expr, tuple):
            op = expr[0]
            if op == "LITERAL":
                return expr[1]
            if op == "COLUMN":
                key = (expr[1].lower(), expr[2].lower()) if expr[1] else (None, expr[2].lower())
                if key not in context:
                    raise MiniSQLError(f"unknown column {'.'.join(part for part in expr[1:] if part)!r}")
                value = context[key]
                if value is _Ambiguous:
                    raise MiniSQLError(f"ambiguous column {expr[2]!r}")
                return value
            if op in {"=", "!=", "<>", "<", ">", "<=", ">="}:
                left = self._eval(expr[1], context)
                right = self._eval(expr[2], context)
                if left is None or right is None:
                    return False
                if op == "=":
                    return left == right
                if op in {"!=", "<>"}:
                    return left != right
                if op == "<":
                    return left < right
                if op == ">":
                    return left > right
                if op == "<=":
                    return left <= right
                if op == ">=":
                    return left >= right
            if op == "AND":
                return self._truthy(self._eval(expr[1], context)) and self._truthy(self._eval(expr[2], context))
            if op == "OR":
                return self._truthy(self._eval(expr[1], context)) or self._truthy(self._eval(expr[2], context))
            if op == "NOT":
                return not self._truthy(self._eval(expr[1], context))
            if op == "IS_NULL":
                return self._eval(expr[1], context) is None
            if op == "IS_NOT_NULL":
                return self._eval(expr[1], context) is not None
        return expr

    def _truthy(self, value: Any) -> bool:
        return bool(value)

    def _sort_value(self, value: Any) -> tuple[int, Any]:
        return (0, None) if value is None else (1, value)

    def _expr_name(self, expr: Any) -> str:
        if isinstance(expr, tuple) and expr[0] == "COLUMN":
            return expr[2]
        return "expr"

    def _star_columns(self, contexts: list[dict[Any, Any]]) -> list[str]:
        if not contexts:
            return []
        return list(dict.fromkeys(contexts[0].get("__columns__", [])))


class _AmbiguousType:
    pass


_Ambiguous = _AmbiguousType()


def connect(path: str | Path) -> Connection:
    return Connection(path)
