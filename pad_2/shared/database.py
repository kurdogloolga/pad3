import sqlite3
from contextlib import contextmanager
from pathlib import Path
from collections.abc import Generator

from shared.config import positive_number, required


@contextmanager
def connect() -> Generator[sqlite3.Connection, None, None]:
    path = Path(required("DB_PATH"))
    # Shorter than the timeouts of the callers, so they receive a 503 instead of giving up first.
    timeout = positive_number("DB_TIMEOUT_SECONDS", 2)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise sqlite3.OperationalError("Database directory is not available") from error
    connection = sqlite3.connect(path, timeout=timeout)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize(schema: str) -> None:
    with connect() as connection:
        connection.executescript(schema)
