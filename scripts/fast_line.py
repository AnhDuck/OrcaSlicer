"""Heavy jobs of this fork wait in the PC's line for memory, with Blender and the other slicers. The line is ramq.py,
installed once per PC from outside this repository. A PC that never had it, such as a GitHub runner, starts jobs directly.
"""
import os
import subprocess
import sys
from pathlib import Path

import fast_limits

BUILDS = {"build", "quick", "deps", "test"}
HEAVY = BUILDS | {"check", "sweep", "repeat", "compare", "profile"}
WAITED = "FAST_LINE_WAITED"


def waited():
    """Whether this process was started by the line, whose first process holds the lock for one job."""
    return WAITED in os.environ


def start(job, names):
    """Start this same command again once there is memory for it, and return its exit code. None: do the job here."""
    if waited() or job not in HEAVY or os.name != "nt":
        return None
    line = Path(os.environ.get("RAMQ_HOME") or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ram-queue") / "ramq.py"
    if not line.is_file():
        if line.parent.is_dir():
            sys.exit(f"fast.py: the PC's memory line is missing {line}. Run its ramq.py install again from the repository that keeps it.")
        return None
    # By day a job may use less memory, so the line learns the two separately.
    return subprocess.run([sys.executable, str(line), "run", "--kind", "orca-build" if job in BUILDS else "orca-test",
                           "--label", " ".join(["OrcaSlicer", job, *names[:3]]), "--key", f"{job} {fast_limits.mode()}",
                           "--", sys.executable, *sys.argv], env={**os.environ, WAITED: "1"}).returncode
