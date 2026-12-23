"""What fast_sweep.judge() calls the same, random and different. Run: python -m unittest scripts.tests.test_fast_sweep"""
import contextlib
import io
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fast_sweep

CRASH = 0xC0000005


def result(code, moves=None, pressure=""):
    return [code, moves and moves + pressure, "" if code == 0 else f"reason {code}", moves]


class Judge(unittest.TestCase):
    PLAIN, FUZZY = {"plate": "cube"}, {"plate": "fuzzy-paint"}

    def check(self, verdict, official, got, changes=PLAIN):
        self.assertEqual(fast_sweep.judge(official, got, changes), verdict)

    def test_the_same_result_is_the_same(self):
        self.check("same", [result(0, "a")] * 3, result(0, "a"))
        self.check("same", [result(-5)] * 3, result(-5))

    def test_other_gcode_or_another_refusal_is_different(self):
        self.check("different", [result(0, "a")] * 3, result(0, "b"))
        self.check("different", [result(-5)] * 3, result(-6))
        self.check("different", [result(0, "a")] * 3, result(0, "b"), self.FUZZY)

    def test_a_crash_or_a_success_without_gcode_is_a_fault_even_if_both_do_it(self):
        self.check("different", [result(CRASH)] * 3, result(CRASH))
        self.check("different", [result(0)] * 3, result(0))

    def test_random_pressure_advance_excuses_nothing_else(self):
        official = [result(0, "a", f" M900 {i}") for i in range(3)]
        self.check("random", official, result(0, "a", " M900 9"))
        self.check("different", official, result(0, "b", " M900 9"))
        self.check("different", official, result(-5))

    def test_only_fuzzy_skin_makes_random_moves(self):
        official = [result(0, x) for x in "abc"]
        self.check("random", official, result(0, "d"), self.FUZZY)
        self.check("different", official, result(0, "d"))

    def test_a_crash_of_the_official_program_excuses_nothing(self):
        self.check("different", [result(CRASH), result(0, "a"), result(0, "a")], result(0, "b"))
        self.check("different", [result(CRASH), result(0, "a"), result(0, "b")], result(0, "c"), self.FUZZY)


class Slices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_the_first_crash_of_the_official_program_is_not_forgotten(self):
        project = self.folder / "cube.3mf"
        project.write_bytes(b"cube")
        official = iter([result(CRASH), result(0, "a"), result(0, "a"), result(0, "a")])
        with mock.patch.object(fast_sweep, "slice_plate", lambda program, *_: next(official) if program == "official" else result(0, "a")), \
                contextlib.redirect_stdout(io.StringIO()):
            different = fast_sweep.compare("official", "ours", "ours", [("cube", {"plate": "cube"}, project)], self.folder, 1, {})
        self.assertEqual(different, ["cube"])

    def test_an_empty_file_is_no_gcode(self):
        def run(command, cwd, **_):
            (cwd / "plate_1.gcode").touch()
            return types.SimpleNamespace(returncode=0)

        with mock.patch.object(fast_sweep.subprocess, "run", run):
            self.assertEqual(fast_sweep.slice_plate("ours", "cube.3mf", self.folder / "out"), [0, None, "", None])


if __name__ == "__main__":
    unittest.main()
