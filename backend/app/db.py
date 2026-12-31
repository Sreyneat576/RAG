"""Connection to PostgreSQL."""

import os
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

ADDING_FILES_LOCK = 1  # save.py uses the same number


def connect() -> psycopg.Connection:
    """Use as `with connect() as db:`. It saves at the end, or changes nothing if there is an error."""
    connection = psycopg.connect(
        host=os.environ.get("DB_HOST", "db"),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        row_factory=dict_row,
    )
    register_vector(connection)
    return connection


@contextmanager
def answering() -> Iterator[bool]:
    """Gives False while files are being added. Otherwise new files wait until the answer is ready."""
    with connect() as db:
        yield db.execute("SELECT pg_try_advisory_xact_lock_shared(%s) AS free", [ADDING_FILES_LOCK]).fetchone()["free"]
