# MiniSQL

MiniSQL is a self-contained, serverless relational database engine. It stores an entire database in one portable `.msql` file and runs in-process through a Python API or the `minisql` command-line shell.

It is intentionally small, dependency-free, and easy to inspect. The storage file is a versioned JSON database image written atomically, so it works across platforms and is friendly to backups, tests, and learning.

## Features

- Single-file durable databases with atomic commits.
- Embedded Python API with context-manager commit/rollback behavior.
- Interactive CLI shell plus `-e` and `-f` batch execution.
- SQL support for `CREATE TABLE`, `DROP TABLE`, `INSERT`, `SELECT`, `UPDATE`, `DELETE`, `BEGIN`, `COMMIT`, and `ROLLBACK`.
- Column types: `INTEGER`, `REAL`, `TEXT`, `BOOLEAN`, and `BLOB`.
- Constraints: `PRIMARY KEY`, `NOT NULL`, and `UNIQUE`.
- Query support for `WHERE`, `AND`, `OR`, `NOT`, comparisons, `IS NULL`, `IS NOT NULL`, aliases, inner joins, `ORDER BY`, and `LIMIT`.

## Install For Development

```bash
python -m pip install -e .
```

## CLI Usage

```bash
minisql demo.msql
```

```sql
CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER);
INSERT INTO users (id, name, age) VALUES (1, 'Ada', 36), (2, 'Grace', 40);
SELECT id, name FROM users WHERE age >= 40;
```

Batch mode:

```bash
minisql demo.msql -e "SELECT * FROM users ORDER BY id;"
minisql demo.msql -f examples/library.sql
```

Shell commands:

```text
.tables
.schema
.schema users
.quit
```

## Python Usage

```python
from minisql import connect

with connect("app.msql") as db:
    db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL);")
    db.execute("INSERT INTO users VALUES (1, 'Ada');")
    result = db.execute("SELECT name FROM users WHERE id = 1;")
    print(result.rows)       # [('Ada',)]
    print(result.as_dicts())  # [{'name': 'Ada'}]
```

## Design Notes

MiniSQL is an embedded database, not a client/server system. A connection loads the database file, executes SQL against an in-memory relational model, and writes the complete file atomically on commit. This keeps the engine understandable and robust for small applications, scripts, demos, and tests.

The file format is intentionally versioned. Future versions can introduce pages, indexes, WAL files, or binary encoding while preserving a migration path from the current portable format.

## Current Limits

MiniSQL focuses on correctness and portability for small databases. It does not yet implement secondary indexes, aggregate functions, foreign keys, concurrent writers, or a cost-based optimizer.
