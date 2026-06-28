from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


FILE_MAGIC = "MINISQL"
FILE_VERSION = 1


class StorageError(Exception):
    pass


@dataclass
class Column:
    name: str
    type: str = "TEXT"
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: Any = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Column":
        return cls(
            name=data["name"],
            type=data.get("type", "TEXT"),
            primary_key=bool(data.get("primary_key", False)),
            not_null=bool(data.get("not_null", False)),
            unique=bool(data.get("unique", False)),
            default=data.get("default"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "primary_key": self.primary_key,
            "not_null": self.not_null,
            "unique": self.unique,
            "default": self.default,
        }


@dataclass
class Table:
    name: str
    columns: list[Column]
    rows: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Table":
        return cls(
            name=data["name"],
            columns=[Column.from_dict(c) for c in data.get("columns", [])],
            rows=[dict(row) for row in data.get("rows", [])],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "columns": [c.to_dict() for c in self.columns],
            "rows": self.rows,
        }

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def column(self, name: str) -> Column:
        folded = name.lower()
        for column in self.columns:
            if column.name.lower() == folded:
                return column
        raise StorageError(f"unknown column {name!r} in table {self.name!r}")


@dataclass
class Database:
    tables: dict[str, Table] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> "Database":
        return cls()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Database":
        if data.get("magic") != FILE_MAGIC:
            raise StorageError("not a MiniSQL database file")
        if data.get("version") != FILE_VERSION:
            raise StorageError(f"unsupported MiniSQL file version {data.get('version')!r}")
        return cls(
            tables={name.lower(): Table.from_dict(table) for name, table in data.get("tables", {}).items()}
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "magic": FILE_MAGIC,
            "version": FILE_VERSION,
            "tables": {table.name: table.to_dict() for table in self.tables.values()},
        }


def load_database(path: str | os.PathLike[str]) -> Database:
    db_path = Path(path)
    if not db_path.exists() or db_path.stat().st_size == 0:
        return Database.empty()
    try:
        with db_path.open("r", encoding="utf-8") as handle:
            return Database.from_dict(json.load(handle))
    except OSError as exc:
        raise StorageError(f"cannot open MiniSQL database file: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise StorageError(f"invalid MiniSQL database file: {exc}") from exc


def save_database(path: str | os.PathLike[str], database: Database) -> None:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(database.to_dict(), indent=2, sort_keys=True, ensure_ascii=False)
    fd, temp_name = tempfile.mkstemp(prefix=f".{db_path.name}.", suffix=".tmp", dir=str(db_path.parent or "."))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, db_path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
