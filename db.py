"""SQLite helpers and one-command database initialization.

Run ``python3 db.py`` to create data/classboard.db from schema.sql.
The command is idempotent: an existing database is left untouched.
"""

import os
import sqlite3

from flask import current_app, g

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.environ.get(
    "CLASSBOARD_DB", os.path.join(BASE_DIR, "data", "classboard.db")
)


def connect_db(db_path):
    """Open a connection with dict-like rows and foreign keys enabled."""
    directory = os.path.dirname(os.path.abspath(db_path))
    if directory and not os.path.isdir(directory):
        os.makedirs(directory)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        connection.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def get_db():
    """Return one connection per Flask request."""
    if "db" not in g:
        g.db = connect_db(current_app.config["DATABASE"])
    return g.db


def close_db(_error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db(db_path=None):
    """Apply schema.sql, creating the database when needed."""
    db_path = db_path or DEFAULT_DB_PATH
    schema_path = os.path.join(BASE_DIR, "schema.sql")
    with open(schema_path, "r", encoding="utf-8") as schema_file:
        schema = schema_file.read()

    connection = connect_db(db_path)
    try:
        connection.executescript(schema)
        connection.commit()
    finally:
        connection.close()
    return db_path


if __name__ == "__main__":
    database = init_db()
    print("数据库已初始化: {}".format(database))
