"""Descriptive ICU measurement analyses with explicit missing-data handling."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from app.db import DEFAULT_DB_PATH, connect
from app.repository import get_measurements


METRICS = {
    "hr_bpm": ("Heart rate", "bpm"),
    "spo2_pct": ("Oxygen saturation", "%"),
    "sbp_mmhg": ("Systolic pressure", "mmHg"),
    "map_mmhg": ("Mean arterial pressure", "mmHg"),
    "resp_per_min": ("Respiratory rate", "breaths/min"),
    "temp_c": ("Temperature", "°C"),
    "dbp_mmhg": ("Diastolic pressure", "mmHg"),
    "lactate": ("Lactate", "source units"),
    "glucose": ("Glucose", "source units"),
    "creatinine": ("Creatinine", "source units"),
    "wbc": ("White blood cells", "source units"),
    "platelets": ("Platelets", "source units"),
    "hgb": ("Hemoglobin", "source units"),
}
CORE_METRICS = tuple(list(METRICS)[:5])


def _validate_metrics(names: tuple[str, ...] | list[str]) -> None:
    unknown = set(names) - METRICS.keys()
    if unknown:
        raise ValueError(f"Unknown metrics: {sorted(unknown)}")


def _bounds(start_hour: float | None, end_hour: float | None) -> tuple[float | None, float | None]:
    for name, value in (("start hour", start_hour), ("end hour", end_hour)):
        if value is not None and (not math.isfinite(float(value)) or float(value) < 1):
            raise ValueError(f"{name} must be at least 1")
    if start_hour is not None and end_hour is not None and start_hour > end_hour:
        raise ValueError("Start hour must not exceed end hour")
    return ((float(start_hour) - 1) * 3600 if start_hour is not None else None,
            (float(end_hour) - 1) * 3600 if end_hour is not None else None)


def patient_rows(subject_id: int, start_hour: float | None = None, end_hour: float | None = None,
                 db_path: Path = DEFAULT_DB_PATH) -> pd.DataFrame:
    start_s, end_s = _bounds(start_hour, end_hour)
    rows = get_measurements(subject_id, start_s, end_s, limit=5000, db_path=db_path)
    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame["icu_hour"] = frame["time_offset_s"] / 3600 + 1
    return frame


def source_for_subject(subject_id: int, db_path: Path = DEFAULT_DB_PATH) -> str:
    connection = connect(db_path)
    try:
        row = connection.execute("SELECT source_name FROM subjects WHERE subject_id=?", (subject_id,)).fetchone()
        if row is None:
            raise ValueError("Patient not found")
        return str(row[0])
    finally:
        connection.close()


def cohort_frame(source_name: str, metrics: tuple[str, ...] | list[str],
                 start_hour: float | None = None, end_hour: float | None = None,
                 level: str = "patient_means", db_path: Path = DEFAULT_DB_PATH) -> pd.DataFrame:
    """Return one row per patient by default; never mix different source cohorts."""
    _validate_metrics(metrics)
    if level != "patient_means":
        raise ValueError("Cohort level must be patient_means")
    start_s, end_s = _bounds(start_hour, end_hour)
    columns = ", ".join(f"AVG(m.{name}) AS {name}" for name in metrics)
    sql = f"SELECT s.subject_id, s.source_subject_id, {columns} FROM subjects s JOIN measurements m ON m.subject_id=s.subject_id WHERE s.source_name=?"
    params: list[object] = [source_name]
    if start_s is not None:
        sql += " AND m.time_offset_s>=?"
        params.append(start_s)
    if end_s is not None:
        sql += " AND m.time_offset_s<=?"
        params.append(end_s)
    sql += " GROUP BY s.subject_id ORDER BY s.subject_id"
    connection = connect(db_path)
    try:
        return pd.read_sql_query(sql, connection, params=params)
    finally:
        connection.close()


def coverage(subject_id: int, source_name: str, scope: str,
             start_hour: float | None = None, end_hour: float | None = None,
             db_path: Path = DEFAULT_DB_PATH) -> pd.DataFrame:
    if scope not in {"patient", "cohort"}:
        raise ValueError("Coverage scope must be patient or cohort")
    start_s, end_s = _bounds(start_hour, end_hour)
    counts = ", ".join(f"COUNT(m.{name}) AS {name}" for name in METRICS)
    sql = f"SELECT COUNT(*) AS total, {counts} FROM measurements m JOIN subjects s ON s.subject_id=m.subject_id WHERE "
    params: list[object]
    if scope == "patient":
        sql += "m.subject_id=?"
        params = [subject_id]
    else:
        sql += "s.source_name=?"
        params = [source_name]
    if start_s is not None:
        sql += " AND m.time_offset_s>=?"
        params.append(start_s)
    if end_s is not None:
        sql += " AND m.time_offset_s<=?"
        params.append(end_s)
    connection = connect(db_path)
    try:
        row = connection.execute(sql, params).fetchone()
    finally:
        connection.close()
    total = int(row["total"])
    return pd.DataFrame([{"metric": name, "label": METRICS[name][0], "observed": int(row[name]),
                          "missing": total - int(row[name]),
                          "coverage_pct": 100 * int(row[name]) / total if total else 0}
                         for name in METRICS])


def filtered_series(frame: pd.DataFrame, metric: str, mode: str = "moving_average",
                    window: int = 3, lower: float | None = None,
                    upper: float | None = None) -> pd.Series:
    _validate_metrics((metric,))
    if mode not in {"none", "moving_average", "threshold"}:
        raise ValueError("Unknown filter")
    if not 1 <= int(window) <= 48:
        raise ValueError("Moving window must be between 1 and 48 hours")
    if lower is not None and upper is not None and lower > upper:
        raise ValueError("Lower threshold must not exceed upper threshold")
    raw = pd.to_numeric(frame[metric], errors="coerce")
    if mode == "none":
        return raw.copy()
    if mode == "threshold":
        return raw.where((lower is None or raw >= lower) & (upper is None or raw <= upper))
    # ICU hours are not assumed continuous: a rolling window uses actual hour offsets.
    result = pd.Series(index=frame.index, dtype=float)
    hours = frame["icu_hour"].to_numpy(dtype=float)
    values = raw.to_numpy(dtype=float)
    for index, hour in enumerate(hours):
        if np.isfinite(values[index]):
            selection = (hours > hour - int(window)) & (hours <= hour) & np.isfinite(values)
            result.loc[frame.index[index]] = float(np.mean(values[selection]))
    return result


def descriptive_stats(frame: pd.DataFrame, metric: str) -> dict[str, float | int | None]:
    _validate_metrics((metric,))
    values = pd.to_numeric(frame[metric], errors="coerce").dropna()
    return {"total": len(frame), "observed": len(values), "missing": len(frame) - len(values),
            "mean": float(values.mean()) if len(values) else None,
            "median": float(values.median()) if len(values) else None,
            "min": float(values.min()) if len(values) else None,
            "max": float(values.max()) if len(values) else None,
            "std": float(values.std()) if len(values) > 1 else None}


def pairwise(frame: pd.DataFrame, x_metric: str, y_metric: str, method: str) -> tuple[pd.DataFrame, float | None]:
    _validate_metrics((x_metric, y_metric))
    if x_metric == y_metric:
        raise ValueError("Choose two different metrics")
    if method not in {"pearson", "spearman"}:
        raise ValueError("Method must be pearson or spearman")
    if frame.empty:
        return frame, None
    paired = frame.dropna(subset=[x_metric, y_metric]).copy()
    if len(paired) < 3 or paired[x_metric].nunique() < 2 or paired[y_metric].nunique() < 2:
        return paired, None
    coefficient = paired[[x_metric, y_metric]].corr(method=method).iloc[0, 1]
    return paired, float(coefficient) if np.isfinite(coefficient) else None


def correlation_matrix(frame: pd.DataFrame, metrics: list[str], method: str) -> tuple[np.ndarray, np.ndarray]:
    _validate_metrics(metrics)
    size = len(metrics)
    coefficients = np.full((size, size), np.nan)
    pair_counts = np.zeros((size, size), dtype=int)
    for i, x_metric in enumerate(metrics):
        for j, y_metric in enumerate(metrics):
            subset = frame[[x_metric, y_metric]].dropna()
            pair_counts[i, j] = len(subset)
            if i == j:
                coefficients[i, j] = 1.0 if len(subset) else np.nan
            elif len(subset) >= 3 and subset[x_metric].nunique() > 1 and subset[y_metric].nunique() > 1:
                coefficients[i, j] = subset.corr(method=method).iloc[0, 1]
    return coefficients, pair_counts
