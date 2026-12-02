import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tools.bookmarks as bookmarks
from core.fast_actions import match_fast_action

FIXTURE = {
    "roots": {
        "bookmark_bar": {
            "children": [
                {"type": "url", "name": "Gmail", "url": "https://mail.google.com/"},
                {
                    "type": "folder",
                    "name": "Trabajo",
                    "children": [
                        {"type": "url", "name": "Jira", "url": "https://jira.example.com/"},
                        {"type": "url", "name": "Ajustes", "url": "chrome://settings"},
                    ],
                },
            ],
        },
        "other": {
            "children": [
                {"type": "url", "name": "Recetas", "url": "https://recipes.example.com/"},
            ],
        },
    },
}


class BookmarkTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        path = Path(self._temp.name) / "Bookmarks"
        path.write_text(json.dumps(FIXTURE), encoding="utf-8")
        env = mock.patch.dict(os.environ, {"ZERO_BOOKMARKS_FILE": str(path)})
        env.start()
        self.addCleanup(env.stop)
        bookmarks.refresh()
        self.addCleanup(bookmarks.refresh)

    def test_bar_and_full_indexes(self):
        bar = bookmarks.load_bar_bookmarks()
        full = bookmarks.load_bookmarks()
        self.assertIn("gmail", bar)
        self.assertIn("jira", bar)
        self.assertNotIn("recetas", bar)
        self.assertIn("recetas", full)

    def test_non_http_urls_are_ignored(self):
        self.assertIsNone(bookmarks.find_bookmark("ajustes"))

    def test_exact_and_fuzzy_lookup(self):
        self.assertEqual(bookmarks.find_bookmark("Gmail"), "https://mail.google.com/")
        self.assertEqual(bookmarks.find_bookmark("gmai"), "https://mail.google.com/")
        self.assertIsNone(bookmarks.find_bookmark("inexistente"))

    def test_bookmark_orders_open_in_the_real_opera(self):
        action = match_fast_action("abre gmail")
        self.assertIsNotNone(action)
        self.assertEqual(action["tool"], "open_in_opera")
        self.assertEqual(action["arguments"]["url"], "https://mail.google.com/")
        self.assertTrue(action["arguments"]["read_title"])

    def test_voice_can_resolve_a_named_bookmark(self):
        from core.wake_word import spoken_command

        self.assertEqual(spoken_command("abre gmail"), "abre https://mail.google.com/")


if __name__ == "__main__":
    unittest.main()
