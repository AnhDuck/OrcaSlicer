"""fast.py through the PC's line for memory-hungry jobs, with stand-ins for the compiler and the line."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

FAST = Path(__file__).resolve().parents[1] / "fast.py"
LINE = """import json, subprocess, sys
open(__file__ + ".asked", "w").write(json.dumps(sys.argv[1:]))
code = subprocess.call(sys.argv[sys.argv.index("--") + 1:])
sys.exit(code - (1 << 32) if code > 0x7FFFFFFF else code)"""


@unittest.skipUnless(os.name == "nt", "the line runs on Windows")
class Line(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.home = self.work / "line"
        (self.work / "bench").mkdir()
        (self.work / "bench/build.py").write_text("import sys\nprint('compiled', *sys.argv[1:])\nsys.exit(3)")

    def start(self):
        env = {**os.environ, "FAST_WORK": str(self.work), "RAMQ_HOME": str(self.home)}
        env.pop("FAST_LINE_WAITED", None)
        return subprocess.Popen([sys.executable, str(FAST), "build", "--all", "OrcaSlicer"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def build(self):
        job = self.start()
        out, err = job.communicate(timeout=60)
        return subprocess.CompletedProcess(job.args, job.returncode, out, err)

    def test_a_build_waits_in_line_while_it_holds_the_lock(self):
        self.home.mkdir()
        (self.home / "ramq.py").write_text(LINE)
        done = self.build()
        self.assertEqual((done.returncode, done.stdout.split()), (3, ["compiled", "OrcaSlicer"]), done.stderr)
        asked = json.loads((self.home / "ramq.py.asked").read_text())
        self.assertEqual(asked[:7], ["run", "--project", "OrcaSlicer", "--guess", "8,10", "--label", "OrcaSlicer build OrcaSlicer"])

    def test_a_crash_code_passes_through(self):
        (self.work / "bench/build.py").write_text("import os\nos._exit(-1073741819)")
        self.home.mkdir()
        (self.home / "ramq.py").write_text(LINE)
        self.assertEqual(self.build().returncode, 0xC0000005)

    def test_a_build_that_changed_while_it_waited_waits_again(self):
        self.home.mkdir()
        (self.home / "ramq.py").write_text(LINE.replace("code = ", """import os
if not os.path.exists(__file__ + ".once"):
    open(__file__ + ".once", "w").close()
    os.environ["FAST_LINE_WAITED"] = "under 2 files"
code = """))
        done = self.build()
        self.assertEqual((done.returncode, done.stdout.split()), (3, ["compiled", "OrcaSlicer"]), done.stderr)
        self.assertTrue((self.home / "ramq.py.once").exists())

    def test_killing_the_job_that_holds_the_lock_ends_its_build(self):
        self.home.mkdir()
        (self.home / "ramq.py").write_text(LINE)
        beat = self.work / "beat"
        (self.work / "bench/build.py").write_text(f"import time\nwhile True: open({str(beat)!r}, 'a').write('x'); time.sleep(.05)")
        job = self.start()
        end = time.monotonic() + 20
        while not beat.exists() and time.monotonic() < end:
            time.sleep(.05)
        job.kill()
        job.communicate()
        time.sleep(.5)
        size = beat.stat().st_size
        time.sleep(.5)
        self.assertEqual(beat.stat().st_size, size)

    def test_a_removed_line_stops_the_build_and_a_pc_without_one_builds(self):
        self.assertEqual(self.build().returncode, 3)
        self.home.mkdir()
        done = self.build()
        self.assertIn("ramq.py install", done.stderr)
        self.assertEqual(done.stdout, "")


if __name__ == "__main__":
    unittest.main()
