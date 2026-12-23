#!/usr/bin/env python3
"""Tests for scripts/fast_space.py and its place in fast.py (stdlib unittest, no external deps).

Run from the repo root:  python3 -m unittest discover -s scripts/tests -t scripts
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import fast  # noqa: E402
import fast_space  # noqa: E402

GB = 1000  # A gigabyte in these tests, so that they write a few kilobytes.

# The folders on the day the limit was made, in GB, when nobody had noticed.
PAST = {"bench/corpus": .3, "bench/out/sweep": 12.3, "build": 12.8, "build-asan-nightly": 4, "build-deps-nightly": 1.8, "build-nightly": 7.3,
        "deps": .8, "deps-nightly": .9, "nightly": .4, "orca": .7, "orca-asan": .4, "ref": .8, "share": .6, "tools": 11.4, "verify": .1,
        "builds/base": 1.8, "builds/dev254": 1.8, "builds/dev": .9, "builds/n11": .9, "builds/n12": .9, "builds/n13": .9, "builds/n14": .9}


def link(target, at):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(at))
    else:
        os.symlink(target, at)


class Work(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name) / "work"
        self.age = 0
        self.free = 500 * GB
        for patch in (mock.patch.object(fast_space, "GB", GB),
                      mock.patch.object(fast_space.shutil, "disk_usage", lambda _: SimpleNamespace(free=self.free))):
            patch.start()
            self.addCleanup(patch.stop)
        (self.work / "bench/out").mkdir(parents=True)
        (self.work / "bench/build.py").write_text("")

    def put(self, name, size):
        """Each file is a minute newer than the one before."""
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * round(size * GB))
        self.age += 60
        when = time.time() - 40000 + self.age
        os.utime(path, (when, when))

    def past(self):
        for name, size in PAST.items():
            self.put(name + {"bench/out/sweep": "/plate_1.gcode"}.get(name, "/OrcaSlicer.dll"), size)

    def space(self):
        return fast_space.Space(self.work, 30 * GB)

    def quietly(self, call, *args, **named):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            call(*args, **named)
        return out.getvalue()

    def exists(self, name):
        return (self.work / name).exists()


class TestLimit(Work):
    def test_the_past_mistake_is_refused(self):
        self.past()
        job = fast.OneJob()
        with mock.patch.object(fast, "OUT", self.work / "bench/out"), mock.patch.object(fast, "SPACE", self.space()):
            with self.assertRaises(SystemExit) as refused, contextlib.redirect_stdout(io.StringIO()) as out:
                with job:
                    self.fail("the job started")
        message = str(refused.exception)
        self.assertIn("The limit is 30 GB", message)
        self.assertLess(message.index("12.8 GB  build "), message.index("11.4 GB  tools "))
        self.assertIn("generated G-code, 12.3 GB", out.getvalue())
        self.assertTrue(self.exists("build/OrcaSlicer.dll"), "only what is certainly made again may go by itself")
        self.assertTrue(job.file.closed)

    def test_a_job_within_the_limit_starts_and_deletes_nothing(self):
        self.put("build-nightly/a", 7)
        self.put("bench/out/one/plate_1.gcode", 1)
        self.put("builds/n1/OrcaSlicer.dll", 1)
        with mock.patch.object(fast, "OUT", self.work / "bench/out"), mock.patch.object(fast, "SPACE", self.space()):
            self.assertEqual(self.quietly(lambda: fast.OneJob().__enter__().__exit__()), "")
        self.assertTrue(self.exists("bench/out/one/plate_1.gcode"))

    def test_deletes_the_cheapest_first_and_no_more_than_needed(self):
        self.put("tools/a", 24)
        self.put("build-asan-nightly/a", 3)
        self.put("bench/out/a/plate_1.gcode", 2)
        self.put("bench/out/b/plate_1.gcode", 2)
        self.quietly(self.space().room)
        self.assertEqual([self.exists(f"bench/out/{n}/plate_1.gcode") for n in "ab"], [False, True])
        self.quietly(self.space().room, needs=4 * GB)
        self.assertFalse(self.exists("build-asan-nightly"))

    def test_never_deletes_what_the_job_writes(self):
        self.put("tools/a", 28)
        self.put("build-asan-nightly/a", 4)
        with self.assertRaises(SystemExit):
            self.space().room({"build-asan-nightly"})
        self.assertTrue(self.exists("build-asan-nightly/a"))

    def test_never_deletes_a_build_that_the_job_names(self):
        self.put("tools/a", 26)
        for name in ("a", "b", "c", "d", "e"):
            self.put(f"builds/{name}/OrcaSlicer.dll", 1)
        with mock.patch.object(fast, "OUT", self.work / "bench/out"), mock.patch.object(fast, "SPACE", self.space()), \
                mock.patch.object(sys, "argv", ["fast.py", "compare", "a", "e"]):
            self.quietly(lambda: fast.OneJob().__enter__().__exit__())
        self.assertEqual([self.exists(f"builds/{n}") for n in "abcde"], [True, False, True, True, True])

    def test_a_job_that_wrote_too_much_is_told_so_and_the_next_one_is_refused(self):
        space = self.space()
        space.room({"build-nightly"})
        self.put("build-nightly/a", 31)
        self.assertIn("31.0 GB", self.quietly(space.settle))
        with self.assertRaises(SystemExit):
            self.space().room()

    def test_does_nothing_outside_the_working_layout(self):
        (self.work / "bench/build.py").unlink()
        self.put("tools/a", 50)
        self.put("bench/out/a.gcode", 1)
        space = self.space()
        space.room(needs=GB)
        space.installed("a")
        space.settle()
        self.assertTrue(self.exists("bench/out/a.gcode"))
        self.assertFalse(self.exists("bench/out/space.json"))


class TestBuilds(Work):
    def test_only_the_newest_and_the_named_stay(self):
        for name in ("old", "dev", "named", "n1", "n2", "n3", "n4"):
            self.put(f"builds/{name}/OrcaSlicer.dll", 1)
        (self.work / "builds/keep.txt").write_text("# compared with\nnamed  # still\n")
        self.quietly(self.space().installed, "n4")
        self.assertEqual(sorted(p.name for p in (self.work / "builds").iterdir()), ["dev", "keep.txt", "n2", "n3", "n4", "named"])

    def test_the_target_of_a_link_stays(self):
        """builds/nightly is a link to the official program, and a build folder holds links into the checkout."""
        self.put("ref/official/OrcaSlicer.dll", 1)
        self.put("nightly/resources/a", 1)
        self.put("tools/a", 28)
        for name in ("a", "b", "c", "d"):
            self.put(f"builds/{name}/OrcaSlicer.dll", 1)
        self.put("build-asan-nightly/src/a", 3)
        link(self.work / "ref/official", self.work / "builds/official")
        link(self.work / "nightly/resources", self.work / "build-asan-nightly/src/resources")
        space = self.space()
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            space.room()
        self.assertEqual(space.total() // GB, 33)
        self.assertFalse(self.exists("build-asan-nightly"))
        self.assertTrue(self.exists("nightly/resources/a"))
        self.assertTrue(self.exists("builds/official/OrcaSlicer.dll"))
        self.assertFalse(fast_space.delete(self.work / "builds/official"))
        self.assertTrue(self.exists("ref/official/OrcaSlicer.dll"))

    def test_what_a_linked_folder_holds_stays(self):
        """The whole of builds, or bench/out, can be a link to another drive."""
        self.put("elsewhere/builds/a/OrcaSlicer.dll", 1)
        self.put("elsewhere/out/a.gcode", 1)
        self.put("tools/a", 40)
        link(self.work / "elsewhere/builds", self.work / "builds")
        (self.work / "bench/out").rmdir()
        link(self.work / "elsewhere/out", self.work / "bench/out")
        space = self.space()
        space.count(everything=True)
        self.assertEqual(list(space.can_go()), [])

    @unittest.skipUnless(os.name == "nt", "elsewhere a file in use can be deleted")
    def test_a_build_in_use_stays_whole(self):
        self.put("builds/a/OrcaSlicer.dll", 1)
        self.put("builds/a/other", 1)
        with open(self.work / "builds/a/OrcaSlicer.dll", "rb"):
            self.assertFalse(fast_space.delete(self.work / "builds/a"))
        self.assertTrue(self.exists("builds/a/other"))


class TestMemory(Work):
    def counted(self, **named):
        """The folders that a check looks into."""
        seen = []
        real = fast_space.measure
        with mock.patch.object(fast_space, "measure", lambda folder: seen.append(Path(folder).name) or real(folder)):
            self.space().room(**named)
        return sorted(seen)

    def setUp(self):
        super().setUp()
        for name in ("tools", "orca", "build-nightly"):
            self.put(f"{name}/a", 1)
        self.space().room()

    def test_counts_only_what_the_job_writes(self):
        self.assertEqual(self.counted(), ["bench"])
        self.assertEqual(self.counted(writes={"tools"}), ["bench", "tools"])

    def test_counts_all_once_a_day(self):
        file = self.work / "bench/out/space.json"
        known = json.loads(file.read_text())
        file.write_text(json.dumps({**known, "counted": known["counted"] - 25 * 3600}))
        self.assertIn("orca", self.counted())
        self.assertNotIn("orca", self.counted())

    def test_counts_all_after_a_killed_job(self):
        self.assertIn("orca", self.counted(killed=True))

    def test_notices_what_was_written_outside_fast_py(self):
        self.put("orca/history", 40)
        self.free -= 40 * GB
        with self.assertRaises(SystemExit) as refused:
            self.space().room()
        self.assertIn("41.0 GB  orca ", str(refused.exception))

    def test_a_new_folder_is_counted_at_once(self):
        self.put("experiment/a", 40)
        with self.assertRaises(SystemExit):
            self.space().room()

    def test_a_damaged_memory_is_made_again(self):
        (self.work / "bench/out/space.json").write_text("{")
        self.assertIn("orca", self.counted())


if __name__ == "__main__":
    unittest.main()
