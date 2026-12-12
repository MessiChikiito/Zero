import tempfile
import unittest
from pathlib import Path

from core import log_files


class LogRotationTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.path = Path(self._temp.name) / "zero_ui.log"
        log_files._checked.clear()

    def test_small_logs_are_left_alone(self):
        self.path.write_text("hola\n", encoding="utf-8")
        self.assertFalse(log_files.rotate(self.path, max_bytes=100))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "hola\n")

    def test_rotation_keeps_three_backups_and_drops_the_oldest(self):
        self.path.write_text("actual\n" * 40, encoding="utf-8")
        (Path(str(self.path) + ".1")).write_text("viejo1\n", encoding="utf-8")
        (Path(str(self.path) + ".2")).write_text("viejo2\n", encoding="utf-8")
        (Path(str(self.path) + ".3")).write_text("viejo3\n", encoding="utf-8")

        self.assertTrue(log_files.rotate(self.path, max_bytes=100, backups=3))

        self.assertFalse(self.path.exists())
        self.assertEqual(Path(str(self.path) + ".1").read_text(encoding="utf-8"), "actual\n" * 40)
        self.assertEqual(Path(str(self.path) + ".2").read_text(encoding="utf-8"), "viejo1\n")
        self.assertEqual(Path(str(self.path) + ".3").read_text(encoding="utf-8"), "viejo2\n")

    def test_a_huge_legacy_log_keeps_only_its_tail(self):
        self.path.write_bytes(b"x" * 1000 + b"\nfinal\n")

        self.assertTrue(log_files.rotate(self.path, max_bytes=100, backups=3))

        archive = Path(str(self.path) + ".1")
        self.assertFalse(self.path.exists())
        self.assertEqual(archive.stat().st_size, 100)
        self.assertTrue(archive.read_bytes().endswith(b"\nfinal\n"))

    def test_append_rotates_before_writing_the_new_line(self):
        self.path.write_text("x" * 200, encoding="utf-8")

        log_files.append(self.path, "nueva línea\n", max_bytes=100, backups=2)

        self.assertEqual(self.path.read_text(encoding="utf-8"), "nueva línea\n")
        self.assertTrue(Path(str(self.path) + ".1").exists())

    def test_tail_lines_reads_the_end_of_a_big_file(self):
        self.path.write_text("".join(f"línea {index}\n" for index in range(1000)),
                             encoding="utf-8", newline="\n")

        lines = log_files.tail_lines(self.path, limit=3, max_bytes=200)

        self.assertEqual(lines, ["línea 997\n", "línea 998\n", "línea 999\n"])

    def test_missing_log_does_not_fail(self):
        self.assertFalse(log_files.rotate(self.path, max_bytes=10))
        with self.assertRaises(OSError):
            log_files.tail_lines(self.path, limit=5)


if __name__ == "__main__":
    unittest.main()
