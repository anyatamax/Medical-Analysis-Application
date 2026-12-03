"""Checks for missing values, observation units and UI-ready results."""

import math
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from app import repository
from app.analysis import measurements as analysis
from app.db import initialize


class MeasurementsAnalysisTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = Path(self.folder.name) / "test.db"
        initialize(self.db)

    def test_missing_values_stay_missing_in_timeline_and_coverage(self):
        patient = repository.create_subject("test-a", db_path=self.db)
        subject_id = patient["subject_id"]
        repository.add_measurement(subject_id, 0, {"hr_bpm": 80, "sbp_mmhg": 120}, db_path=self.db)
        repository.add_measurement(subject_id, 3600, {"sbp_mmhg": 122}, db_path=self.db)
        repository.add_measurement(subject_id, 7200, {"hr_bpm": 100, "sbp_mmhg": 124}, db_path=self.db)
        frame = analysis.patient_rows(subject_id, db_path=self.db)
        self.assertEqual(frame.icu_hour.tolist(), [1, 2, 3])
        self.assertEqual(analysis.descriptive_stats(frame, "hr_bpm")["observed"], 2)
        smoothed = analysis.filtered_series(frame, "hr_bpm", window=3)
        self.assertEqual(smoothed.iloc[0], 80)
        self.assertTrue(math.isnan(smoothed.iloc[1]))
        self.assertEqual(smoothed.iloc[2], 90)
        thresholded = analysis.filtered_series(frame, "hr_bpm", mode="threshold", upper=90)
        self.assertTrue(math.isnan(thresholded.iloc[2]))
        completeness = analysis.coverage(subject_id, repository.USER_SOURCE, "patient", db_path=self.db)
        self.assertEqual(completeness.set_index("metric").loc["hr_bpm", "observed"], 2)

    def test_patient_means_are_one_point_per_patient(self):
        for index, value in enumerate((70, 80, 90), start=1):
            subject = repository.create_subject(f"person-{index}", db_path=self.db)
            for hour in range(2):
                repository.add_measurement(subject["subject_id"], hour * 3600,
                                           {"hr_bpm": value + hour, "sbp_mmhg": 100 + index * 10 + hour},
                                           db_path=self.db)
        frame = analysis.cohort_frame(repository.USER_SOURCE, ["hr_bpm", "sbp_mmhg"], db_path=self.db)
        self.assertEqual(len(frame), 3)
        paired, coefficient = analysis.pairwise(frame, "hr_bpm", "sbp_mmhg", "pearson")
        self.assertEqual(len(paired), 3)
        self.assertAlmostEqual(coefficient, 1.0)
        matrix, counts = analysis.correlation_matrix(frame, ["hr_bpm", "sbp_mmhg"], "spearman")
        self.assertEqual(counts[0, 1], 3)
        self.assertAlmostEqual(matrix[0, 1], 1.0)

    def test_undefined_correlation_and_invalid_bounds(self):
        frame = pd.DataFrame({"hr_bpm": [80, None, 80], "sbp_mmhg": [120, 122, 124]})
        paired, coefficient = analysis.pairwise(frame, "hr_bpm", "sbp_mmhg", "pearson")
        self.assertEqual(len(paired), 2)
        self.assertIsNone(coefficient)
        with self.assertRaises(ValueError):
            analysis.patient_rows(1, start_hour=4, end_hour=2, db_path=self.db)


if __name__ == "__main__":
    unittest.main()
