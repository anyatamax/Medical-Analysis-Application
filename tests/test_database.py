"""Integration checks for the Clinical_data database stage."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import repository
from app.db import initialize
from app.db import SCHEMA_PATH
from app.importers.clinical import EXTRA_FIELD_MAP, FIELD_MAP, import_batch
from app.importers.user_csv import import_csv

FIELDS = (*FIELD_MAP, *EXTRA_FIELD_MAP, "Age", "Gender", "ICULOS", "SepsisLabel")
HEADER = "|".join(FIELDS) + "\n"


def psv_row(**values):
    return "|".join(str(values.get(field, "NaN")) for field in FIELDS) + "\n"


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "test.db"
        initialize(self.db)

    def test_import_idempotence_nulls_and_atomic_rejection(self):
        good = self.root / "p000001.psv"
        good.write_text(HEADER + psv_row(O2Sat=98, Temp=37, SBP=120, MAP=85, DBP=70, Resp=18,
                                         Lactate=2.1, Unit1=1, HospAdmTime=-10, Age=50, Gender=1,
                                         ICULOS=2, SepsisLabel=0)
                        + psv_row(HR=80, O2Sat=97, Temp=37, SBP=121, MAP=86, DBP=71,
                                  Resp=19, Age=50, Gender=1, ICULOS=3, SepsisLabel=1))
        self.assertEqual(import_batch([good], self.db, repository.SOURCE_NAME),
                         {"new_subjects": 1, "new_measurements": 2})
        self.assertEqual(import_batch([good], self.db, repository.SOURCE_NAME),
                         {"new_subjects": 0, "new_measurements": 0})
        subject = repository.list_subjects(db_path=self.db)[0]
        rows = repository.get_measurements(subject["subject_id"], db_path=self.db)
        self.assertIsNone(rows[0]["hr_bpm"])
        self.assertEqual(rows[0]["time_offset_s"], 3600)
        self.assertEqual(rows[1]["sepsis_label"], 1)
        self.assertEqual(rows[0]["lactate"], 2.1)
        self.assertEqual(rows[0]["hosp_adm_time"], -10)
        self.assertEqual(rows[0]["source_fields_loaded"], 1)
        bad = self.root / "bad.psv"
        bad.write_text(HEADER + psv_row(HR=80, Age=50, Gender=1, ICULOS=1, SepsisLabel=2))
        with self.assertRaises(ValueError):
            import_batch([good, bad], self.db, repository.SOURCE_NAME)
        self.assertEqual(repository.verify(self.db)["counts"]["measurements"], 2)

    def test_local_crud_correlation_and_backup(self):
        subject = repository.create_subject("demo", 40, "0", self.db)
        added = repository.add_measurement(subject["subject_id"], 0, {"hr_bpm": 80}, 0, self.db)
        edited = repository.update_measurement(added["measurement_id"], {"hr_bpm": 82}, self.db)
        self.assertEqual(edited["hr_bpm"], 82)
        saved = repository.save_correlation("hr_bpm", "spo2_pct", "spearman", 0.3, 10,
                                            {"subject_id": subject["subject_id"]}, self.db)
        self.assertEqual(saved["method"], "spearman")
        self.assertTrue(repository.delete_measurement(added["measurement_id"], self.db))
        backup = self.root / "copy.db"
        repository.backup(backup, self.db)
        self.assertEqual(repository.verify(backup)["integrity"], "ok")
        with self.assertRaises(FileExistsError):
            repository.backup(backup, self.db)

    def test_user_csv_import_and_bad_file(self):
        csv_path = self.root / "new.csv"
        csv_path.write_text("patient_id,ICULOS,HR,O2Sat,SepsisLabel\npatient-a,1,80,98,0\npatient-a,2,,97,1\n")
        self.assertEqual(import_csv(csv_path, self.db)["new_measurements"], 2)
        self.assertEqual(import_csv(csv_path, self.db)["new_measurements"], 0)
        invalid = self.root / "invalid.csv"
        invalid.write_text("patient_id,ICULOS,HR\npatient-b,1,70\npatient-b,bad,80\n")
        with self.assertRaises(ValueError):
            import_csv(invalid, self.db)
        self.assertEqual(repository.verify(self.db)["counts"]["subjects"], 1)
        self.assertEqual(repository.verify(self.db)["foreign_key_errors"], [])

    def test_v1_migration_preserves_existing_measurements(self):
        legacy = self.root / "legacy.db"
        added_names = set(EXTRA_FIELD_MAP.values()) | {"source_fields_loaded"}
        old_schema = "\n".join(
            line for line in SCHEMA_PATH.read_text().splitlines()
            if line.strip().split(" ")[0] not in added_names
        )
        connection = sqlite3.connect(legacy)
        connection.executescript(old_schema)
        connection.execute("PRAGMA user_version=1")
        connection.execute("INSERT INTO subjects(source_name,source_subject_id) VALUES (?,?)",
                           (repository.SOURCE_NAME, "legacy-patient"))
        connection.execute("""INSERT INTO measurements(subject_id,source_row_id,time_offset_s,
                            time_basis,hr_bpm,sepsis_label) VALUES (1,'1',0,'icu_admission',80,0)""")
        connection.commit()
        connection.close()
        initialize(legacy)
        result = repository.get_measurements(1, db_path=legacy)[0]
        self.assertEqual(result["hr_bpm"], 80)
        self.assertIsNone(result["lactate"])
        self.assertEqual(repository.verify(legacy)["schema_version"], 2)


if __name__ == "__main__":
    unittest.main()
