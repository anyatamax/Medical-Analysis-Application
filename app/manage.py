"""Direct maintenance commands for the Clinical_data SQLite database.

Run `python3 -m app.manage --help` from the Project directory.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path

from app import repository
from app.db import DEFAULT_DB_PATH, PROJECT_ROOT, initialize
from app.importers.clinical import import_batch, select_files
from app.importers.user_csv import import_csv


def _print(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "verify", "subjects", "correlations"):
        sub.add_parser(name)
    import_parser = sub.add_parser("import-clinical")
    import_parser.add_argument("--limit", type=int, default=100)
    import_parser.add_argument("--all", action="store_true")
    import_parser.add_argument("--batch-size", type=int, default=100)
    import_parser.add_argument("--data-dir", type=Path)
    csv_parser = sub.add_parser("import-csv")
    csv_parser.add_argument("path", type=Path)
    measure_parser = sub.add_parser("measurements")
    measure_parser.add_argument("--subject", type=int, required=True)
    measure_parser.add_argument("--start-hour", type=float)
    measure_parser.add_argument("--end-hour", type=float)
    measure_parser.add_argument("--limit", type=int, default=100)
    subject_parser = sub.add_parser("add-subject")
    subject_parser.add_argument("--id")
    subject_parser.add_argument("--age", type=float)
    subject_parser.add_argument("--gender", choices=("0", "1"))
    add_parser = sub.add_parser("add-measurement")
    add_parser.add_argument("--subject", type=int, required=True)
    add_parser.add_argument("--hour", type=float, required=True, help="Hours since ICU admission (first hour = 1)")
    add_parser.add_argument("--metrics", type=json.loads, default={}, help='JSON object, e.g. {"hr_bpm":80}')
    add_parser.add_argument("--label", type=int, choices=(0, 1))
    update_parser = sub.add_parser("update-measurement")
    update_parser.add_argument("--id", type=int, required=True)
    update_parser.add_argument("--changes", type=json.loads, required=True)
    delete_parser = sub.add_parser("delete-measurement")
    delete_parser.add_argument("--id", type=int, required=True)
    correlation_parser = sub.add_parser("save-correlation")
    correlation_parser.add_argument("--x", required=True)
    correlation_parser.add_argument("--y", required=True)
    correlation_parser.add_argument("--method", choices=("pearson", "spearman"), required=True)
    correlation_parser.add_argument("--coefficient", type=float, required=True)
    correlation_parser.add_argument("--n-pairs", type=int, required=True)
    correlation_parser.add_argument("--filters", type=json.loads, default={})
    backup_parser = sub.add_parser("backup")
    backup_parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "init":
            initialize(DEFAULT_DB_PATH)
            result = {"status": "initialized", "db_path": str(DEFAULT_DB_PATH)}
        elif args.command == "import-clinical":
            if args.batch_size < 1:
                raise ValueError("batch_size must be positive")
            initialize(DEFAULT_DB_PATH)
            data_dir = args.data_dir or Path(os.environ.get("APP_DATA_DIR", PROJECT_ROOT)) / (
                "Clinical_data/challenge-2019/1.0.0/training/training_setA")
            files = select_files(data_dir, None if args.all else args.limit)
            totals = {"new_subjects": 0, "new_measurements": 0}
            for start in range(0, len(files), args.batch_size):
                batch = import_batch(files[start:start + args.batch_size], DEFAULT_DB_PATH,
                                     f"PhysioNet_Challenge2019_{data_dir.name}")
                for key, value in batch.items():
                    totals[key] += value
            result = {"selected_files": len(files), **totals}
        elif args.command == "import-csv":
            initialize(DEFAULT_DB_PATH)
            result = import_csv(args.path, db_path=DEFAULT_DB_PATH)
        elif args.command == "verify":
            result = repository.verify(DEFAULT_DB_PATH)
        elif args.command == "subjects":
            result = repository.list_subjects(db_path=DEFAULT_DB_PATH)
        elif args.command == "measurements":
            result = repository.get_measurements(
                subject_id=args.subject,
                start_s=(args.start_hour - 1) * 3600 if args.start_hour is not None else None,
                end_s=(args.end_hour - 1) * 3600 if args.end_hour is not None else None,
                limit=args.limit, db_path=DEFAULT_DB_PATH)
        elif args.command == "add-subject":
            result = repository.create_subject(args.id, args.age, args.gender, DEFAULT_DB_PATH)
        elif args.command == "add-measurement":
            result = repository.add_measurement(args.subject, (args.hour - 1) * 3600,
                                                args.metrics, args.label, DEFAULT_DB_PATH)
        elif args.command == "update-measurement":
            result = repository.update_measurement(args.id, args.changes, DEFAULT_DB_PATH)
        elif args.command == "delete-measurement":
            result = repository.delete_measurement(args.id, DEFAULT_DB_PATH)
        elif args.command == "save-correlation":
            result = repository.save_correlation(args.x, args.y, args.method,
                                                 args.coefficient, args.n_pairs,
                                                 args.filters, DEFAULT_DB_PATH)
        elif args.command == "correlations":
            result = repository.list_correlations(db_path=DEFAULT_DB_PATH)
        elif args.command == "backup":
            result = {"backup_path": repository.backup(args.destination, DEFAULT_DB_PATH)}
        else:
            parser.error(f"Unknown command: {args.command}")
            return
        _print(result)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
