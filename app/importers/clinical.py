"""Import hourly PhysioNet/CinC Challenge 2019 PSV measurements into SQLite.

Run from the Project directory:
    python3 -m app.importers.clinical --limit 100

One PSV file creates one source subject and many hourly measurement rows.
The source file remains unchanged. Re-running the importer skips existing rows.
"""

from __future__ import annotations

import argparse
import csv
import math
import os
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.db import DEFAULT_DB_PATH, PROJECT_ROOT, ensure_schema, transaction


FIELD_MAP = {
    "HR": "hr_bpm",
    "O2Sat": "spo2_pct",
    "Temp": "temp_c",
    "SBP": "sbp_mmhg",
    "MAP": "map_mmhg",
    "DBP": "dbp_mmhg",
    "Resp": "resp_per_min",
}
EXTRA_FIELD_MAP = {
    "EtCO2": "etco2", "BaseExcess": "base_excess", "HCO3": "hco3", "FiO2": "fio2",
    "pH": "ph", "PaCO2": "paco2", "SaO2": "sao2", "AST": "ast", "BUN": "bun",
    "Alkalinephos": "alkalinephos", "Calcium": "calcium", "Chloride": "chloride",
    "Creatinine": "creatinine", "Bilirubin_direct": "bilirubin_direct",
    "Glucose": "glucose", "Lactate": "lactate", "Magnesium": "magnesium",
    "Phosphate": "phosphate", "Potassium": "potassium",
    "Bilirubin_total": "bilirubin_total", "TroponinI": "troponin_i",
    "Hct": "hct", "Hgb": "hgb", "PTT": "ptt", "WBC": "wbc",
    "Fibrinogen": "fibrinogen", "Platelets": "platelets",
    "Unit1": "unit1", "Unit2": "unit2", "HospAdmTime": "hosp_adm_time",
}
REQUIRED_FIELDS = set(FIELD_MAP) | set(EXTRA_FIELD_MAP) | {"Age", "Gender", "ICULOS", "SepsisLabel"}
DEFAULT_DATA_DIR = PROJECT_ROOT / "Clinical_data" / "challenge-2019" / "1.0.0" / "training" / "training_setA"


def optional_number(value: Optional[str], field: str, filename: str) -> Optional[float]:
    if value is None or value.strip() in ("", "NaN"):
        return None
    try:
        number = float(value)
    except ValueError as exc:
        raise ValueError(f"{filename}: non-numeric {field}={value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{filename}: non-finite {field}={value!r}")
    return number


def read_psv(path: Path) -> Tuple[Optional[float], Optional[str], List[Tuple[object, ...]], int]:
    """Validate one source file and return subject metadata and SQL-ready rows."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="|")
        missing = REQUIRED_FIELDS - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name}: missing columns {sorted(missing)}")
        rows = list(reader)
    if not rows:
        raise ValueError(f"{path.name}: empty PSV file")

    ages = {optional_number(row["Age"], "Age", path.name) for row in rows}
    ages.discard(None)
    genders = {row["Gender"].strip() for row in rows if row["Gender"].strip() not in ("", "NaN")}
    if len(ages) > 1 or len(genders) > 1:
        raise ValueError(f"{path.name}: Age or Gender changes within one stay")
    age = next(iter(ages), None)
    gender = next(iter(genders), None)
    if gender is not None and gender not in ("0", "1"):
        raise ValueError(f"{path.name}: unexpected Gender code {gender!r}")

    measurements: List[Tuple[object, ...]] = []
    seen_hours = set()
    positive_hours = 0
    for row_number, row in enumerate(rows, start=1):
        hour_value = optional_number(row["ICULOS"], "ICULOS", path.name)
        if hour_value is None or hour_value < 1 or not hour_value.is_integer():
            raise ValueError(f"{path.name}: invalid ICULOS at row {row_number}: {row['ICULOS']!r}")
        hour = int(hour_value)
        if hour in seen_hours:
            raise ValueError(f"{path.name}: duplicate ICU hour {hour}")
        seen_hours.add(hour)
        label = row["SepsisLabel"].strip()
        if label not in ("0", "1"):
            raise ValueError(f"{path.name}: invalid SepsisLabel at row {row_number}: {label!r}")
        positive_hours += label == "1"
        values = tuple(optional_number(row[source], source, path.name)
                       for source in (*FIELD_MAP, *EXTRA_FIELD_MAP))
        measurements.append((str(row_number), float((hour - 1) * 3600), "icu_admission", *values,
                             int(label), 1))
    return age, gender, measurements, positive_hours


def select_files(data_dir: Path, limit: Optional[int]) -> List[Path]:
    files = sorted(data_dir.glob("*.psv"))
    if not files:
        raise FileNotFoundError(f"No PSV files in {data_dir}")
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be positive")
        files = files[:limit]
    return files


def import_batch(files: Sequence[Path], db_path: Path, source_name: str) -> Dict[str, int]:
    """Import a batch in one transaction, rolling it back on any bad source file."""
    with transaction(db_path) as connection:
        ensure_schema(connection)
        before_subjects = connection.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
        before_measurements = connection.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]
        for path in files:
            age, gender, rows, _ = read_psv(path)
            connection.execute(
                "INSERT OR IGNORE INTO subjects (source_name, source_subject_id, age_years, gender_code) VALUES (?, ?, ?, ?)",
                (source_name, path.stem, age, gender),
            )
            subject_id = connection.execute(
                "SELECT subject_id FROM subjects WHERE source_name = ? AND source_subject_id = ?",
                (source_name, path.stem),
            ).fetchone()[0]
            columns = ("source_row_id", "time_offset_s", "time_basis", *FIELD_MAP.values(),
                       *EXTRA_FIELD_MAP.values(), "sepsis_label", "source_fields_loaded")
            names = ", ".join(("subject_id", *columns))
            placeholders = ", ".join("?" for _ in range(len(columns) + 1))
            connection.executemany(
                f"INSERT OR IGNORE INTO measurements ({names}) VALUES ({placeholders})",
                [(subject_id, *row) for row in rows],
            )
            # Rows imported before schema v2 need their remaining source fields filled once.
            missing = connection.execute(
                "SELECT COUNT(*) FROM measurements WHERE subject_id=? AND source_fields_loaded=0 AND is_local_edit=0",
                (subject_id,),
            ).fetchone()[0]
            if missing:
                assignments = ", ".join(f"{name}=?" for name in EXTRA_FIELD_MAP.values())
                connection.executemany(
                    f"UPDATE measurements SET {assignments}, source_fields_loaded=1 "
                    "WHERE subject_id=? AND source_row_id=? AND source_fields_loaded=0 AND is_local_edit=0",
                    [(*row[3 + len(FIELD_MAP):3 + len(FIELD_MAP) + len(EXTRA_FIELD_MAP)],
                      subject_id, row[0]) for row in rows],
                )
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign key violations: {violations[:3]}")
        after_subjects = connection.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
        after_measurements = connection.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]
    return {
        "new_subjects": after_subjects - before_subjects,
        "new_measurements": after_measurements - before_measurements,
    }


def write_manifest(path: Path, files: Iterable[Path], source_name: str, data_root: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("source_name", "source_subject_id", "file_path", "hourly_rows", "positive_label_hours"))
        for file in files:
            _, _, rows, positive_hours = read_psv(file)
            writer.writerow((source_name, file.stem, file.resolve().relative_to(data_root.resolve()).as_posix(),
                             len(rows), positive_hours))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100, help="Patient PSV files to import (default: 100)")
    parser.add_argument("--all", action="store_true", help="Import all PSV files currently present")
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--data-root", type=Path, default=Path(os.environ.get("APP_DATA_DIR", PROJECT_ROOT)))
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    data_dir = args.data_dir or args.data_root / "Clinical_data" / "challenge-2019" / "1.0.0" / "training" / "training_setA"
    files = select_files(data_dir, None if args.all else args.limit)
    source_name = f"PhysioNet_Challenge2019_{data_dir.name}"
    if args.dry_run:
        details = [read_psv(file) for file in files]
        print(f"Available files: {len(list(data_dir.glob('*.psv')))}; selected: {len(files)}")
        print(f"Hourly rows: {sum(len(item[2]) for item in details)}; subjects with positive labels: {sum(item[3] > 0 for item in details)}")
        return
    totals = {"new_subjects": 0, "new_measurements": 0}
    for start in range(0, len(files), args.batch_size):
        result = import_batch(files[start:start + args.batch_size], args.db, source_name)
        for key in totals:
            totals[key] += result[key]
    print(f"Selected PSV files: {len(files)}; new rows: {totals}")
    if args.manifest:
        write_manifest(args.manifest, files, source_name, args.data_root)
        print("Manifest:", args.manifest)


if __name__ == "__main__":
    main()
