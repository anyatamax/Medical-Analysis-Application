"""Validated SQL operations for the Clinical_data stage.

The Dash application can call these methods directly; each opens its own SQLite connection.
Source PSV rows are read-only; users can add, edit and delete local rows.
"""

from __future__ import annotations

import json
import math
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from app.db import DEFAULT_DB_PATH, connect, transaction

METRICS = ("hr_bpm", "spo2_pct", "temp_c", "sbp_mmhg", "map_mmhg", "dbp_mmhg", "resp_per_min")
METRIC_SET = set(METRICS)
SOURCE_NAME = "PhysioNet_Challenge2019_training_setA"
USER_SOURCE = "User_Clinical"


def _limit(value: Any, maximum: int = 500) -> int:
    value = int(value)
    if not 1 <= value <= maximum:
        raise ValueError(f"limit must be between 1 and {maximum}")
    return value


def _number(value: Any, name: str, *, minimum: float | None = None) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise ValueError(f"{name} is outside the valid range")
    return result


def _label(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if value in (0, 1, "0", "1") and not isinstance(value, bool):
        return int(value)
    raise ValueError("sepsis_label must be 0, 1 or null")


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def list_subjects(source_name: str | None = None, limit: int = 100, offset: int = 0,
                  db_path: Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    limit = _limit(limit)
    if int(offset) < 0:
        raise ValueError("offset must be non-negative")
    connection = connect(db_path)
    try:
        query = """SELECT s.subject_id, s.source_name, s.source_subject_id, s.age_years,
                          s.gender_code, COUNT(m.measurement_id) AS measurement_count,
                          MAX(m.sepsis_label) AS ever_positive
                   FROM subjects s LEFT JOIN measurements m ON m.subject_id = s.subject_id"""
        params: list[Any] = []
        if source_name:
            query += " WHERE s.source_name = ?"
            params.append(source_name)
        query += " GROUP BY s.subject_id ORDER BY s.source_name, s.source_subject_id LIMIT ? OFFSET ?"
        params.extend((limit, int(offset)))
        return [dict(row) for row in connection.execute(query, params)]
    finally:
        connection.close()


def get_measurements(subject_id: int, start_s: float | None = None, end_s: float | None = None,
                     limit: int = 500, offset: int = 0,
                     db_path: Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    limit = _limit(limit, 5000)
    if int(offset) < 0:
        raise ValueError("offset must be non-negative")
    connection = connect(db_path)
    try:
        query = "SELECT * FROM measurements WHERE subject_id = ?"
        params: list[Any] = [int(subject_id)]
        if start_s is not None:
            query += " AND time_offset_s >= ?"
            params.append(_number(start_s, "start_s", minimum=0))
        if end_s is not None:
            query += " AND time_offset_s <= ?"
            params.append(_number(end_s, "end_s", minimum=0))
        query += " ORDER BY time_offset_s, measurement_id LIMIT ? OFFSET ?"
        params.extend((limit, int(offset)))
        return [dict(row) for row in connection.execute(query, params)]
    finally:
        connection.close()


def create_subject(source_subject_id: str | None = None, age_years: float | None = None,
                   gender_code: str | None = None, db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    source_subject_id = (source_subject_id or f"local-{uuid.uuid4().hex}").strip()
    if not source_subject_id or len(source_subject_id) > 100:
        raise ValueError("source_subject_id must contain 1–100 characters")
    age = _number(age_years, "age_years", minimum=0)
    if gender_code not in (None, "0", "1"):
        raise ValueError("gender_code must be 0, 1 or null")
    with transaction(db_path) as connection:
        cursor = connection.execute(
            "INSERT INTO subjects(source_name, source_subject_id, age_years, gender_code) VALUES (?, ?, ?, ?)",
            (USER_SOURCE, source_subject_id, age, gender_code),
        )
        return dict(connection.execute("SELECT * FROM subjects WHERE subject_id=?", (cursor.lastrowid,)).fetchone())


def add_measurement(subject_id: int, time_offset_s: float, metrics: dict[str, Any] | None = None,
                    sepsis_label: int | None = None, db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    metrics = metrics or {}
    unknown = set(metrics) - METRIC_SET
    if unknown:
        raise ValueError(f"Unknown metrics: {sorted(unknown)}")
    values = [_number(metrics.get(name), name) for name in METRICS]
    time_value = _number(time_offset_s, "time_offset_s", minimum=0)
    label = _label(sepsis_label)
    with transaction(db_path) as connection:
        if connection.execute("SELECT 1 FROM subjects WHERE subject_id=?", (int(subject_id),)).fetchone() is None:
            raise ValueError("subject_id does not exist")
        cursor = connection.execute(
            """INSERT INTO measurements(subject_id, source_row_id, time_offset_s, time_basis,
                   hr_bpm, spo2_pct, temp_c, sbp_mmhg, map_mmhg, dbp_mmhg, resp_per_min,
                   sepsis_label, is_local_edit) VALUES (?, ?, ?, 'icu_admission', ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            (int(subject_id), f"local:{uuid.uuid4().hex}", time_value, *values, label),
        )
        return dict(connection.execute("SELECT * FROM measurements WHERE measurement_id=?", (cursor.lastrowid,)).fetchone())


def update_measurement(measurement_id: int, changes: dict[str, Any],
                       db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    allowed = METRIC_SET | {"time_offset_s", "sepsis_label"}
    if not changes or set(changes) - allowed:
        raise ValueError(f"Changes must use fields: {sorted(allowed)}")
    cleaned = {key: (_label(value) if key == "sepsis_label" else
                     _number(value, key, minimum=0 if key == "time_offset_s" else None))
               for key, value in changes.items()}
    with transaction(db_path) as connection:
        previous = connection.execute("SELECT * FROM measurements WHERE measurement_id=?", (int(measurement_id),)).fetchone()
        if previous is None:
            raise ValueError("measurement_id does not exist")
        if not previous["is_local_edit"]:
            raise ValueError("Source measurements are read-only; add a local record instead")
        assignments = ", ".join(f"{name}=?" for name in cleaned)
        connection.execute(f"UPDATE measurements SET {assignments} WHERE measurement_id=?",
                           (*cleaned.values(), int(measurement_id)))
        return dict(connection.execute("SELECT * FROM measurements WHERE measurement_id=?", (int(measurement_id),)).fetchone())


def delete_measurement(measurement_id: int, db_path: Path = DEFAULT_DB_PATH) -> bool:
    with transaction(db_path) as connection:
        cursor = connection.execute("DELETE FROM measurements WHERE measurement_id=? AND is_local_edit=1",
                                    (int(measurement_id),))
        if cursor.rowcount == 0:
            raise ValueError("Local measurement not found; source measurements cannot be deleted")
        return True


def save_correlation(x_metric: str, y_metric: str, method: str, coefficient: float,
                     n_pairs: int, filters: dict[str, Any] | None = None,
                     db_path: Path = DEFAULT_DB_PATH, source_name: str = SOURCE_NAME) -> dict[str, Any]:
    from app.analysis.measurements import METRICS as ANALYSIS_METRICS
    if x_metric not in ANALYSIS_METRICS or y_metric not in ANALYSIS_METRICS or x_metric == y_metric:
        raise ValueError("Choose two different measurement metrics")
    if method not in ("pearson", "spearman"):
        raise ValueError("method must be pearson or spearman")
    coefficient = _number(coefficient, "coefficient")
    if coefficient is None or not -1 <= coefficient <= 1:
        raise ValueError("coefficient must be between -1 and 1")
    if int(n_pairs) < 3:
        raise ValueError("n_pairs must be at least 3")
    filter_json = json.dumps(filters or {}, ensure_ascii=False, allow_nan=False, sort_keys=True)
    with transaction(db_path) as connection:
        cursor = connection.execute(
            """INSERT INTO correlation_results(source_name,x_metric,y_metric,method,coefficient,n_pairs,filter_json)
               VALUES (?,?,?,?,?,?,?)""",
            (source_name, x_metric, y_metric, method, coefficient, int(n_pairs), filter_json),
        )
        return dict(connection.execute("SELECT * FROM correlation_results WHERE correlation_id=?",
                                       (cursor.lastrowid,)).fetchone())


def list_correlations(limit: int = 100, db_path: Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    connection = connect(db_path)
    try:
        return [dict(row) for row in connection.execute(
            "SELECT * FROM correlation_results ORDER BY correlation_id DESC LIMIT ?", (_limit(limit),))]
    finally:
        connection.close()


def verify(db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    connection = connect(db_path)
    try:
        tables = ("subjects", "measurements", "signal_records", "beat_annotations", "image_assets",
                  "image_labels", "correlation_results", "spectrum_results", "image_processing_results")
        counts = {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}
        return {
            "schema_version": connection.execute("PRAGMA user_version").fetchone()[0],
            "integrity": connection.execute("PRAGMA integrity_check").fetchone()[0],
            "foreign_key_errors": [tuple(row) for row in connection.execute("PRAGMA foreign_key_check")],
            "counts": counts,
            "positive_measurements": connection.execute(
                "SELECT COUNT(*) FROM measurements WHERE sepsis_label=1").fetchone()[0],
            "subjects_with_positive_label": connection.execute(
                "SELECT COUNT(DISTINCT subject_id) FROM measurements WHERE sepsis_label=1").fetchone()[0],
            "clinical_source_rows_missing_fields": connection.execute(
                """SELECT COUNT(*) FROM measurements m JOIN subjects s ON s.subject_id=m.subject_id
                   WHERE s.source_name=? AND m.source_fields_loaded=0""", (SOURCE_NAME,)
            ).fetchone()[0],
        }
    finally:
        connection.close()


def backup(destination: Path, db_path: Path = DEFAULT_DB_PATH) -> str:
    destination = Path(destination).expanduser().resolve()
    if destination == Path(db_path).expanduser().resolve():
        raise ValueError("Backup destination must differ from the live database")
    if destination.exists():
        raise FileExistsError(f"Backup already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    source = connect(db_path)
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return str(destination)
