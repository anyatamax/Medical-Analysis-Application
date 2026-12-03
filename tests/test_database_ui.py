"""Database callbacks return a value for every declared Dash output."""

import unittest

from dash import Dash

from app import database_ui


class DatabaseUiTest(unittest.TestCase):
    def test_clearing_selected_row_resets_every_editor_field(self):
        app = Dash(__name__)
        database_ui.register_callbacks(app)
        callback = next(
            item for item in app.callback_map.values()
            if isinstance(item["output"], list)
            and any(output.component_id == "db-detail" for output in item["output"])
        )

        result = callback["callback"].__wrapped__([], [], "subjects")

        self.assertEqual(len(result), len(callback["output"]))
        self.assertTrue(all(value is None for value in result[1:]))


if __name__ == "__main__":
    unittest.main()
