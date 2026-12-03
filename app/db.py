"""Shared SQLite connection and schema setup."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = Path(os.environ.get("APP_DB_PATH", PROJECT_ROOT / "project.db"))
SCHEMA_PATH = PROJECT_ROOT / "schema.sql"
SCHEMA_VERSION = 2
MIGRATION_002 = PROJECT_ROOT / "migrations" / "002_full_clinical_fields.sql"


def connect(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a connection with foreign-key checks enabled for this connection."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def ensure_schema(connection: sqlite3.Connection) -> None:
    """Initialize an empty or pre-versioned database without losing its rows."""
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RuntimeError(f"Database version {version} is newer than supported version {SCHEMA_VERSION}")
    if version == 0:
        schema = SCHEMA_PATH.read_text(encoding="utf-8").replace("PRAGMA foreign_keys = ON;", "")
        try:
            connection.executescript(f"BEGIN;\n{schema}\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
        except Exception:
            connection.rollback()
            raise
    elif version == 1:
        migration = MIGRATION_002.read_text(encoding="utf-8")
        try:
            connection.executescript(f"BEGIN;\n{migration}\nPRAGMA user_version = 2;\nCOMMIT;")
        except Exception:
            connection.rollback()
            raise
    required = {"subjects", "measurements", "signal_records", "beat_annotations",
                "image_assets", "image_labels", "correlation_results", "spectrum_results",
                "image_processing_results"}
    existing = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not required <= existing:
        raise RuntimeError(f"Incomplete database schema: missing {sorted(required - existing)}")
    columns = {row[1] for row in connection.execute("PRAGMA table_info(measurements)")}
    if not {"platelets", "hosp_adm_time", "source_fields_loaded"} <= columns:
        raise RuntimeError("Incomplete Clinical_data measurement schema")


def initialize(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Prepare the database for local service use."""
    connection = connect(db_path)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        ensure_schema(connection)
    finally:
        connection.close()


@contextmanager
def transaction(db_path: Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Commit a successful batch, roll back on error, and always close."""
    connection = connect(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()
