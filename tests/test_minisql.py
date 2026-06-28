from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from minisql import MiniSQLError, connect


class MiniSQLTests(unittest.TestCase):
    def temp_path(self, name: str) -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Path(directory.name) / name

    def test_create_insert_select_persists(self):
        path = self.temp_path("people.msql")
        with connect(path) as db:
            db.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER);")
            db.execute("INSERT INTO people (id, name, age) VALUES (1, 'Ada', 36), (2, 'Grace', 40);")
            result = db.execute("SELECT name, age FROM people WHERE age >= 40;")
            self.assertEqual(result.columns, ["name", "age"])
            self.assertEqual(result.rows, [("Grace", 40)])

        with connect(path) as db:
            self.assertEqual(db.execute("SELECT id, name FROM people ORDER BY id DESC LIMIT 1;").rows, [(2, "Grace")])

    def test_constraints_are_enforced(self):
        path = self.temp_path("constraints.msql")
        with connect(path) as db:
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT UNIQUE, name TEXT NOT NULL);")
            db.execute("INSERT INTO users VALUES (1, 'a@example.test', 'Ada');")
            with self.assertRaises(MiniSQLError):
                db.execute("INSERT INTO users VALUES (1, 'b@example.test', 'Grace');")
            with self.assertRaises(MiniSQLError):
                db.execute("INSERT INTO users VALUES (2, 'a@example.test', 'Grace');")
            with self.assertRaises(MiniSQLError):
                db.execute("INSERT INTO users VALUES (3, 'c@example.test', NULL);")

    def test_update_delete_and_rollback(self):
        path = self.temp_path("changes.msql")
        with connect(path) as db:
            db.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, done BOOLEAN);")
            db.execute("INSERT INTO items VALUES (1, 'ship', false), (2, 'polish', false);")
            self.assertEqual(db.execute("UPDATE items SET done = true WHERE id = 1;").rowcount, 1)
            self.assertEqual(db.execute("DELETE FROM items WHERE done = false;").rowcount, 1)
            self.assertEqual(db.execute("SELECT name FROM items;").rows, [("ship",)])
            db.execute("BEGIN;")
            db.execute("INSERT INTO items VALUES (3, 'temporary', false);")
            db.execute("ROLLBACK;")
            self.assertEqual(db.execute("SELECT id FROM items ORDER BY id;").rows, [(1,)])

    def test_join_alias_order_limit(self):
        path = self.temp_path("library.msql")
        with connect(path) as db:
            db.executescript(
                """
                CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
                CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, author_id INTEGER NOT NULL, year INTEGER);
                INSERT INTO authors VALUES (1, 'Le Guin'), (2, 'Butler');
                INSERT INTO books VALUES (1, 'Earthsea', 1, 1968), (2, 'Kindred', 2, 1979);
                """
            )
            result = db.execute(
                """
                SELECT b.title, a.name AS author
                FROM books AS b
                JOIN authors AS a ON b.author_id = a.id
                WHERE b.year > 1970
                ORDER BY b.title DESC
                LIMIT 1;
                """
            )
            self.assertEqual(result.columns, ["title", "author"])
            self.assertEqual(result.rows, [("Kindred", "Butler")])

    def test_null_predicates(self):
        path = self.temp_path("nulls.msql")
        with connect(path) as db:
            db.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT);")
            db.execute("INSERT INTO notes VALUES (1, NULL), (2, 'hello');")
            self.assertEqual(db.execute("SELECT id FROM notes WHERE body IS NULL;").rows, [(1,)])
            self.assertEqual(db.execute("SELECT id FROM notes WHERE body IS NOT NULL;").rows, [(2,)])


if __name__ == "__main__":
    unittest.main()
