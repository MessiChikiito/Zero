import tkinter as tk
import unittest

import core.album_backdrop as album_backdrop
import core.mini_player as mini_player
from core import pattern_gallery


class PatternGalleryTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.picks = []
        self.gallery = pattern_gallery.PatternGallery(
            self.root, current="particulas", on_pick=self.picks.append,
        )
        self.addCleanup(self.gallery.close)

    def test_shows_every_pattern_once(self):
        self.gallery.open()

        self.assertEqual(set(self.gallery._cards), set(album_backdrop.PATTERNS))
        self.assertEqual(len(self.gallery._cards), len(album_backdrop.PATTERNS))

    def test_clicking_a_card_applies_that_pattern(self):
        self.gallery.open()

        self.gallery._pick("estrellas")

        self.assertEqual(self.picks, ["estrellas"])
        self.assertEqual(self.gallery.current, "estrellas")

    def test_filter_keeps_only_matching_cards(self):
        self.gallery.open()

        self.gallery._filter.set("onda")
        self.gallery._apply_filter()

        visibles = {key for key, card in self.gallery._cards.items() if card["frame"].winfo_manager()}
        self.assertEqual(visibles, {"onda", "ondas_sonoras", "ondas_cuadradas"})
        self.assertIn("3 de", self.gallery._count.cget("text"))

    def test_thumbnails_arrive_for_every_pattern(self):
        self.gallery.open()
        for _ in range(200):
            self.gallery._pump()
            self.root.update()
            if len(self.gallery._photos) == len(self.gallery._cards):
                break

        self.assertEqual(len(self.gallery._photos), len(self.gallery._cards))


class GalleryEntryPointTests(unittest.TestCase):
    def test_every_group_uses_known_labels(self):
        for _title, keys in mini_player._PATTERN_GROUPS:
            for key in keys:
                self.assertIn(key, mini_player._PATTERN_LABELS)
                self.assertIn(key, album_backdrop.PATTERNS)

    def test_scenes_and_gradients_are_both_listed(self):
        from core import effects

        self.assertGreaterEqual(len(effects.SCENES), 25)
        for key in effects.SCENES:
            self.assertIn(key, album_backdrop.PATTERNS)

    def test_every_gallery_pattern_can_be_selected_in_settings(self):
        import zero_chat

        for key in album_backdrop.PATTERNS:
            self.assertIn(key, zero_chat._PATTERN_TITLES)
            self.assertIn(zero_chat._PATTERN_TITLES[key], zero_chat._PATTERN_KEYS_BY_TITLE)


if __name__ == "__main__":
    unittest.main()
