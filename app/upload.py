"""Validate a Dash CSV upload and import its parsed rows into SQLite."""

from __future__ import annotations

import base64
import binascii
import tempfile
from pathlib import Path

from app.db import DEFAULT_DB_PATH
from app.importers.user_csv import MAX_BYTES, import_csv


def import_uploaded_csv(contents: str | None, filename: str | None,
                        db_path: Path = DEFAULT_DB_PATH) -> dict[str, int]:
    if not filename or Path(filename).suffix.lower() != ".csv" or not contents:
        raise ValueError("Choose a .csv file")
    try:
        payload = base64.b64decode(contents.partition(",")[2], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid CSV upload") from exc
    if len(payload) > MAX_BYTES:
        raise ValueError("CSV exceeds the 10 MB limit")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "uploaded.csv"
        path.write_bytes(payload)
        return import_csv(path, db_path=db_path)
