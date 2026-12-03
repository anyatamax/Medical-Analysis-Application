"""Server-side database browsing stays bounded and respects source boundaries."""

import tempfile
import unittest
from pathlib import Path

from app import database_browser, repository
from app.db import initialize


class DatabaseBrowserTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = Path(self.folder.name) / "browser.db"
        initialize(self.db)
        first = repository.create_subject("alpha", db_path=self.db)
        self.subject_id = first["subject_id"]
        repository.create_subject("beta", db_path=self.db)
        for hour in range(3):
            repository.add_measurement(self.subject_id, hour * 3600,
                                       {"hr_bpm": 80 + hour}, db_path=self.db)

    def test_pagination_filters_and_detail(self):
        first_page, total = database_browser.browse("measurements", page_size=2, db_path=self.db)
        second_page, second_total = database_browser.browse("measurements", page=1, page_size=2, db_path=self.db)
        self.assertEqual((total, second_total), (3, 3))
        self.assertEqual((len(first_page), len(second_page)), (2, 1))
        self.assertNotEqual(first_page[0]["measurement_id"], second_page[0]["measurement_id"])
        filtered, count = database_browser.browse("measurements", subject_id=self.subject_id,
                                                   source=repository.USER_SOURCE, search="81.0", db_path=self.db)
        self.assertEqual(count, 1)
        self.assertEqual(filtered[0]["hr_bpm"], 81)
        detail = database_browser.detail("measurements", filtered[0]["measurement_id"], db_path=self.db)
        self.assertEqual(detail["source_row_id"].startswith("local:"), True)
        self.assertEqual(database_browser.counts(self.db)["subjects"], 2)

    def test_empty_future_tables_and_rejected_table_name(self):
        rows, total = database_browser.browse("image_assets", db_path=self.db)
        self.assertEqual((rows, total), ([], 0))
        with self.assertRaises(ValueError):
            database_browser.browse("subjects; DROP TABLE subjects", db_path=self.db)
        with self.assertRaises(ValueError):
            database_browser.browse("subjects", page_size=1000, db_path=self.db)


if __name__ == "__main__":
    unittest.main()
