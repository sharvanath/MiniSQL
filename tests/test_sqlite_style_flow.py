from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from minisql import MiniSQLError, connect


class SQLiteStyleFlowTests(unittest.TestCase):
    """CRUD flow adapted from the simple sqlite3 smoke-test script."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "test.msql"
        self.conn = connect(self.db_path)
        self.addCleanup(self.conn.close)

    def create_table(self):
        self.conn.execute(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                age INTEGER
            );
            """
        )

        self.assertIn("users", self.conn.db.tables)
        self.assertEqual(
            self.conn.db.tables["users"].column_names,
            ["id", "name", "email", "age"],
        )

    def insert_data(self):
        users = [
            (1, "Alice", "alice@example.com", 30),
            (2, "Bob", "bob@example.com", 25),
            (3, "Charlie", "charlie@example.com", 35),
        ]
        values = ", ".join(
            f"({id}, '{name}', '{email}', {age})"
            for id, name, email, age in users
        )

        result = self.conn.execute(
            f"INSERT INTO users (id, name, email, age) VALUES {values};"
        )
        self.assertEqual(result.rowcount, len(users))

        rows = self.conn.execute("SELECT id, name, email, age FROM users ORDER BY id;").rows
        self.assertEqual(len(rows), len(users))

        alice = self.conn.execute(
            "SELECT name, age FROM users WHERE email = 'alice@example.com';"
        ).rows
        self.assertEqual(alice, [("Alice", 30)])

        with self.assertRaises(MiniSQLError):
            self.conn.execute(
                "INSERT INTO users VALUES (4, 'Other Alice', 'alice@example.com', 31);"
            )

    def select_data(self, expected_count):
        rows = self.conn.execute("SELECT id, name, email, age FROM users ORDER BY id;").rows
        self.assertEqual(len(rows), expected_count)
        return rows

    def update_data(self):
        result = self.conn.execute("UPDATE users SET age = 31 WHERE name = 'Alice';")
        self.assertEqual(result.rowcount, 1)

        age = self.conn.execute("SELECT age FROM users WHERE name = 'Alice';").rows
        self.assertEqual(age, [(31,)])

    def delete_data(self):
        result = self.conn.execute("DELETE FROM users WHERE name = 'Bob';")
        self.assertEqual(result.rowcount, 1)

        bob = self.conn.execute("SELECT id FROM users WHERE name = 'Bob';").rows
        self.assertEqual(bob, [])

    def index_example_currently_unsupported(self):
        with self.assertRaises(MiniSQLError):
            self.conn.execute("CREATE INDEX idx_users_age ON users (age);")

    def test_sqlite_style_crud_flow(self):
        self.create_table()
        self.insert_data()
        self.select_data(expected_count=3)

        self.update_data()
        rows_after_update = self.select_data(expected_count=3)
        self.assertIn((1, "Alice", "alice@example.com", 31), rows_after_update)

        self.delete_data()
        rows_after_delete = self.select_data(expected_count=2)
        self.assertEqual(
            rows_after_delete,
            [
                (1, "Alice", "alice@example.com", 31),
                (3, "Charlie", "charlie@example.com", 35),
            ],
        )

        self.index_example_currently_unsupported()
