"""Bounded, read-only browser for the project's known SQLite tables."""

from __future__ import annotations

from pathlib import Path

from app.db import DEFAULT_DB_PATH, connect


TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "subjects": ("subject_id", "source_name", "source_subject_id", "age_years", "gender_code"),
    "measurements": ("measurement_id", "subject_id", "source_row_id", "time_offset_s",
                     "hr_bpm", "spo2_pct", "temp_c", "sbp_mmhg", "map_mmhg", "dbp_mmhg",
                     "resp_per_min", "sepsis_label", "is_local_edit"),
    "signal_records": ("signal_id", "subject_id", "source_record_id", "signal_type",
                       "sample_rate_hz", "duration_s", "lead_name", "file_path"),
    "beat_annotations": ("annotation_id", "signal_id", "sample_index", "symbol", "aami_group"),
    "image_assets": ("image_id", "subject_id", "source_image_id", "modality", "file_path",
                     "width_px", "height_px", "finding_labels_raw"),
    "image_labels": ("image_label_id", "image_id", "label_code", "label_status", "label_source"),
    "correlation_results": ("correlation_id", "source_name", "x_metric", "y_metric", "method",
                            "coefficient", "n_pairs", "created_at"),
    "spectrum_results": ("spectrum_id", "signal_id", "method", "start_s", "end_s", "sample_rate_hz", "created_at"),
    "image_processing_results": ("processing_id", "image_id", "method", "output_path", "created_at"),
}

TABLE_DESCRIPTIONS = {
    "subjects": "One record per subject within its source cohort.",
    "measurements": "One ICU hour per row. Empty measurements remain SQL NULL.",
    "signal_records": "ECG/EEG file paths, sample rates and recording metadata.",
    "beat_annotations": "Annotations linked to individual biomedical signals.",
    "image_assets": "Medical image paths, dimensions and source metadata.",
    "image_labels": "Individual findings linked to medical images.",
    "correlation_results": "Saved Pearson and Spearman calculations.",
    "spectrum_results": "Saved frequency analyses and their parameters.",
    "image_processing_results": "Saved processing runs and output paths.",
}

# The joins identify the owning subject; they never merge patients across cohorts.
OWNER = {
    "subjects": ("", "t.source_name", "t.subject_id"),
    "measurements": ("JOIN subjects s ON s.subject_id=t.subject_id", "s.source_name", "t.subject_id"),
    "signal_records": ("JOIN subjects s ON s.subject_id=t.subject_id", "s.source_name", "t.subject_id"),
    "beat_annotations": ("JOIN signal_records r ON r.signal_id=t.signal_id JOIN subjects s ON s.subject_id=r.subject_id",
                         "s.source_name", "r.subject_id"),
    "image_assets": ("JOIN subjects s ON s.subject_id=t.subject_id", "s.source_name", "t.subject_id"),
    "image_labels": ("JOIN image_assets a ON a.image_id=t.image_id JOIN subjects s ON s.subject_id=a.subject_id",
                     "s.source_name", "a.subject_id"),
    "correlation_results": ("", "t.source_name", None),
    "spectrum_results": ("JOIN signal_records r ON r.signal_id=t.signal_id JOIN subjects s ON s.subject_id=r.subject_id",
                         "s.source_name", "r.subject_id"),
    "image_processing_results": ("JOIN image_assets a ON a.image_id=t.image_id JOIN subjects s ON s.subject_id=a.subject_id",
                                 "s.source_name", "a.subject_id"),
}


def counts(db_path: Path = DEFAULT_DB_PATH) -> dict[str, int]:
    connection = connect(db_path)
    try:
        return {name: connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                for name in TABLE_COLUMNS}
    finally:
        connection.close()


def sources(db_path: Path = DEFAULT_DB_PATH) -> list[str]:
    connection = connect(db_path)
    try:
        return [row[0] for row in connection.execute("SELECT DISTINCT source_name FROM subjects ORDER BY source_name")]
    finally:
        connection.close()


def browse(table: str, *, source: str | None = None, subject_id: int | None = None,
           search: str = "", page: int = 0, page_size: int = 15,
           db_path: Path = DEFAULT_DB_PATH) -> tuple[list[dict], int]:
    """Return only one page and the filtered total; table/column SQL is allowlisted."""
    if table not in TABLE_COLUMNS:
        raise ValueError("Unknown database table")
    if not isinstance(page, int) or page < 0 or not isinstance(page_size, int) or not 1 <= page_size <= 100:
        raise ValueError("Invalid page or page size")
    if subject_id is not None and (not isinstance(subject_id, int) or subject_id < 1):
        raise ValueError("Invalid subject ID")
    search = (search or "").strip()
    if len(search) > 100:
        raise ValueError("Search is limited to 100 characters")
    join, source_expr, subject_expr = OWNER[table]
    where: list[str] = []
    params: list[object] = []
    if source:
        where.append(f"{source_expr}=?")
        params.append(source)
    if subject_id is not None and subject_expr:
        where.append(f"{subject_expr}=?")
        params.append(subject_id)
    if search:
        searchable = TABLE_COLUMNS[table]
        where.append("(" + " OR ".join(f"CAST(t.{column} AS TEXT) LIKE ?" for column in searchable) + ")")
        params.extend([f"%{search}%"] * len(searchable))
    from_sql = f"FROM {table} t {join}"
    if where:
        from_sql += " WHERE " + " AND ".join(where)
    columns = ", ".join(f"t.{name}" for name in TABLE_COLUMNS[table])
    key = TABLE_COLUMNS[table][0]
    connection = connect(db_path)
    try:
        total = int(connection.execute(f"SELECT COUNT(*) {from_sql}", params).fetchone()[0])
        rows = [dict(row) for row in connection.execute(
            f"SELECT {columns} {from_sql} ORDER BY t.{key} DESC LIMIT ? OFFSET ?",
            [*params, page_size, page * page_size])]
        return rows, total
    finally:
        connection.close()


def detail(table: str, row_id: int, db_path: Path = DEFAULT_DB_PATH) -> dict | None:
    if table not in TABLE_COLUMNS:
        raise ValueError("Unknown database table")
    key = TABLE_COLUMNS[table][0]
    connection = connect(db_path)
    try:
        row = connection.execute(f"SELECT * FROM {table} WHERE {key}=?", (int(row_id),)).fetchone()
        return dict(row) if row is not None else None
    finally:
        connection.close()
