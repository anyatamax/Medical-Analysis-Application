"""Import a small user-provided Clinical_data-style CSV into SQLite.

Columns: patient_id, ICULOS, and at least one of HR/O2Sat/Temp/SBP/MAP/DBP/Resp.
Optional columns: Age, Gender, SepsisLabel. A repeated file does not duplicate rows.
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from app.db import DEFAULT_DB_PATH, transaction
from app.importers.clinical import FIELD_MAP, optional_number
from app.repository import USER_SOURCE

MAX_BYTES = 10 * 1024 * 1024


def import_csv(path: Path, db_path: Path = DEFAULT_DB_PATH) -> dict[str, int]:
    path = Path(path).expanduser().resolve()
    if path.suffix.lower() != ".csv":
        raise ValueError("User measurements must be a .csv file")
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("CSV exceeds the 10 MB limit")
    file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = set(reader.fieldnames or ())
        if not {"patient_id", "ICULOS"} <= fields or not fields.intersection(FIELD_MAP):
            raise ValueError("CSV needs patient_id, ICULOS and at least one vital-sign column")
        parsed = []
        for number, row in enumerate(reader, 2):
            patient_id = (row["patient_id"] or "").strip()
            if not patient_id or len(patient_id) > 100:
                raise ValueError(f"Row {number}: patient_id must contain 1–100 characters")
            hour = optional_number(row["ICULOS"], "ICULOS", path.name)
            if hour is None or hour < 1 or not hour.is_integer():
                raise ValueError(f"Row {number}: ICULOS must be a positive whole number")
            age = optional_number(row.get("Age"), "Age", path.name)
            if age is not None and age < 0:
                raise ValueError(f"Row {number}: Age must be non-negative")
            gender = (row.get("Gender") or "").strip() or None
            if gender not in (None, "0", "1"):
                raise ValueError(f"Row {number}: Gender must be 0, 1 or blank")
            label_text = (row.get("SepsisLabel") or "").strip()
            if label_text not in ("", "0", "1"):
                raise ValueError(f"Row {number}: SepsisLabel must be 0, 1 or blank")
            label = int(label_text) if label_text else None
            metrics = [optional_number(row.get(field), field, path.name) for field in FIELD_MAP]
            parsed.append((patient_id, age, gender, str(number - 1), (int(hour) - 1) * 3600,
                           *metrics, label))
    if not parsed:
        raise ValueError("CSV has no data rows")
    with transaction(db_path) as connection:
        before_subjects = connection.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
        before_rows = connection.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]
        for patient_id, age, gender, source_row, offset, *rest in parsed:
            connection.execute("""INSERT OR IGNORE INTO subjects(source_name,source_subject_id,age_years,gender_code)
                                  VALUES (?,?,?,?)""", (USER_SOURCE, patient_id, age, gender))
            subject_id = connection.execute(
                "SELECT subject_id FROM subjects WHERE source_name=? AND source_subject_id=?",
                (USER_SOURCE, patient_id),
            ).fetchone()[0]
            connection.execute("""INSERT OR IGNORE INTO measurements
                (subject_id,source_row_id,time_offset_s,time_basis,hr_bpm,spo2_pct,temp_c,
                 sbp_mmhg,map_mmhg,dbp_mmhg,resp_per_min,sepsis_label,is_local_edit)
                VALUES (?, ?, ?, 'icu_admission', ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (subject_id, f"csv:{file_hash}:{source_row}", offset, *rest),
            )
        return {
            "new_subjects": connection.execute("SELECT COUNT(*) FROM subjects").fetchone()[0] - before_subjects,
            "new_measurements": connection.execute("SELECT COUNT(*) FROM measurements").fetchone()[0] - before_rows,
        }
