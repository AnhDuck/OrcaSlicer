"""Heavy jobs of this fork wait in the PC's line for memory, with Blender and the other slicers. The line is ramq.py,
installed once per PC from outside this repository. A PC that never had it, such as a GitHub runner, starts jobs directly.
"""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

import fast_limits

BUILDS = {"build", "quick", "deps", "test"}
HEAVY = BUILDS | {"check", "sweep", "repeat", "compare", "profile"}
WAITED = "FAST_LINE_WAITED"
CHANGED = 3975  # exit code of a job that must wait again, because what it compiles changed while it waited


def waited():
    """The size this job waited with, if the line started this process. Its first process then holds the lock for one job."""
    return os.environ.get(WAITED)


def end_together():
    """Whatever ends this process ends all it starts. Otherwise a killed job would leave its build running without the lock."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = ctypes.c_void_p
    limits = (ctypes.c_byte * (144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112))()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000  # its flags: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))  # never closed here: Windows does, when this process ends
    if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) \
            or not kernel.AssignProcessToJobObject(job, ctypes.c_void_p(kernel.GetCurrentProcess())):
        sys.exit(f"fast.py: the job could not be tied to its lock (error {ctypes.get_last_error()}), so nothing was started.")


def start(job, names, size):
    """Start this same command again once there is memory for it, and return its exit code. None: do the job here.
    size: how much a build compiles, because one file says nothing about the memory for a hundred."""
    if waited() or job not in HEAVY or os.name != "nt":
        return None
    line = Path(os.environ.get("RAMQ_HOME") or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ram-queue") / "ramq.py"
    if not line.is_file():
        if line.parent.is_dir():
            sys.exit(f"fast.py: the PC's memory line is missing {line}. Run its ramq.py install again from the repository that keeps it.")
        return None
    end_together()
    # By day a job may use less memory. The labels of builds change all the time, so only a build's targets count.
    key = " ".join([job, *(sorted(names) if job in BUILDS else []), size, fast_limits.mode()])
    return subprocess.run([sys.executable, str(line), "run", "--project", "OrcaSlicer", "--guess", "8,10" if job in BUILDS else "4,6",
                           "--label", " ".join(["OrcaSlicer", job, *names[:3]]), "--key", key,
                           "--", sys.executable, *sys.argv], env={**os.environ, WAITED: size}).returncode
