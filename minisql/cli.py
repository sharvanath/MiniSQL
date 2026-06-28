from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path
from typing import TextIO

from .engine import MiniSQLError, QueryResult, connect


PROMPT = "minisql> "
MORE_PROMPT = "      -> "


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="minisql", description="MiniSQL embedded database shell")
    parser.add_argument("database", help="path to a MiniSQL database file")
    parser.add_argument("-e", "--execute", help="execute SQL and exit")
    parser.add_argument("-f", "--file", help="execute SQL from a file and exit")
    args = parser.parse_args(argv)

    try:
        with connect(args.database) as conn:
            if args.execute:
                return run_sql(conn, args.execute, sys.stdout)
            if args.file:
                sql = Path(args.file).read_text(encoding="utf-8")
                return run_sql(conn, sql, sys.stdout)
            return repl(conn, sys.stdin, sys.stdout)
    except MiniSQLError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def repl(conn, stdin: TextIO, stdout: TextIO) -> int:
    print("MiniSQL 0.1.0. Type .help for help, .quit to exit.", file=stdout)
    buffer: list[str] = []
    while True:
        prompt = PROMPT if not buffer else MORE_PROMPT
        print(prompt, end="", file=stdout, flush=True)
        line = stdin.readline()
        if not line:
            break
        stripped = line.strip()
        if not buffer and stripped.startswith("."):
            if handle_dot_command(conn, stripped, stdout):
                break
            continue
        buffer.append(line)
        if stripped.endswith(";"):
            sql = "".join(buffer)
            buffer.clear()
            try:
                run_sql(conn, sql, stdout)
            except MiniSQLError as exc:
                print(f"error: {exc}", file=stdout)
    return 0


def handle_dot_command(conn, command: str, stdout: TextIO) -> bool:
    args = shlex.split(command)
    name = args[0]
    if name in {".quit", ".exit"}:
        return True
    if name == ".help":
        print(".tables             list tables", file=stdout)
        print(".schema [table]     show CREATE TABLE statements", file=stdout)
        print(".quit               exit the shell", file=stdout)
        return False
    if name == ".tables":
        print(" ".join(sorted(table.name for table in conn.db.tables.values())), file=stdout)
        return False
    if name == ".schema":
        tables = conn.db.tables.values()
        if len(args) == 2:
            tables = [conn._table(args[1])]
        for table in tables:
            defs = []
            for column in table.columns:
                parts = [column.name, column.type]
                if column.primary_key:
                    parts.extend(["PRIMARY", "KEY"])
                else:
                    if column.not_null:
                        parts.extend(["NOT", "NULL"])
                    if column.unique:
                        parts.append("UNIQUE")
                defs.append(" ".join(parts))
            print(f"CREATE TABLE {table.name} ({', '.join(defs)});", file=stdout)
        return False
    print(f"unknown command: {name}", file=stdout)
    return False


def run_sql(conn, sql: str, stdout: TextIO) -> int:
    for result in conn.executescript(sql):
        print_result(result, stdout)
    return 0


def print_result(result: QueryResult, stdout: TextIO) -> None:
    if result.columns:
        widths = [len(column) for column in result.columns]
        for row in result.rows:
            for idx, value in enumerate(row):
                widths[idx] = max(widths[idx], len(format_value(value)))
        print(" | ".join(column.ljust(widths[idx]) for idx, column in enumerate(result.columns)), file=stdout)
        print("-+-".join("-" * width for width in widths), file=stdout)
        for row in result.rows:
            print(" | ".join(format_value(value).ljust(widths[idx]) for idx, value in enumerate(row)), file=stdout)
    elif result.rowcount:
        print(f"{result.rowcount} row{'s' if result.rowcount != 1 else ''} affected", file=stdout)


def format_value(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value)


if __name__ == "__main__":
    raise SystemExit(main())
