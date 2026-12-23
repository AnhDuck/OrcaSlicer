"""What fast_sweep.compare() calls the same, random and different. Run: python -m unittest scripts.tests.test_fast_sweep"""
import contextlib
import io
import itertools
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fast_sweep

CRASH = 0xC0000005


class Compare(unittest.TestCase):
    def different(self, official, ours):
        """official and ours: what one slice after the other gives, as (exit code, G-code or None)."""
        results = {"official": itertools.cycle(official), "ours": itertools.cycle(ours)}

        def slice_plate(program, project, folder):
            code, gcode = next(results[program])
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "log.txt").write_text("")
            (folder / "plate_1.gcode").unlink(missing_ok=True)
            if gcode is not None:
                (folder / "plate_1.gcode").write_text(gcode)
            return code, gcode

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(fast_sweep, "slice_plate", slice_plate), \
                contextlib.redirect_stdout(io.StringIO()):
            project = Path(folder) / "project.3mf"
            project.write_text("")
            return fast_sweep.compare("official", "ours", "ours", [("name", {"plate": "cube"}, project)], Path(folder) / "out", 1, {}) == ["name"]

    def test_the_same_result_is_the_same(self):
        self.assertFalse(self.different([(0, "G1 X1\n")], [(0, "G1 X1\n")]))
        self.assertFalse(self.different([(-5, None)], [(-5, None)]))

    def test_other_gcode_or_another_refusal_is_different(self):
        self.assertTrue(self.different([(0, "G1 X1\n")], [(0, "G1 X2\n")]))
        self.assertTrue(self.different([(-5, None)], [(-6, None)]))

    def test_a_crash_or_a_success_without_gcode_is_a_fault_even_if_both_do_it(self):
        self.assertTrue(self.different([(CRASH, None)], [(CRASH, None)]))
        self.assertTrue(self.different([(0, None)], [(0, None)]))

    def test_only_what_is_random_in_the_official_program_may_differ(self):
        official = [(0, f"G1 X1\n{'M900 K0 ; Override' * i}\nG1 X2\n".replace("\n\n", "\n")) for i in range(4)]
        self.assertFalse(self.different(official, [(0, "G1 X1\nG1 X2\n")]))
        self.assertTrue(self.different(official, [(0, "G1 X1\nG1 X3\n")]))
        self.assertTrue(self.different(official, [(CRASH, None)]))
        self.assertFalse(self.different([(0, f"G1 X{i}\n") for i in range(4)], [(0, "G1 X9\n")]))


if __name__ == "__main__":
    unittest.main()
