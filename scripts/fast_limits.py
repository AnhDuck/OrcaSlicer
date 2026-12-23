"""How much of the machine the tools of this fork may use. Every program they start inherits it and cannot leave it.

  day     half the processor cores, lowest priority, 10 GB of memory: for when somebody works at the machine (the default)
  night   everything, still below normal priority

Speeds are only comparable within one of the two, so the results of the official release are kept for each.
"""
import ctypes
import os
import sys
from pathlib import Path

WORK = Path(os.environ.get("FAST_WORK", Path(__file__).resolve().parents[2]))
CHOICE = WORK / "bench/out/limit.txt"
MEMORY_GB = 10
IDLE_PRIORITY, BELOW_NORMAL_PRIORITY = 0x40, 0x4000


def mode():
    return CHOICE.read_text().strip() if CHOICE.exists() else "day"


def cores():
    """The logical processors to use. By day the upper half, as both threads of a core count as neighbours."""
    count = os.cpu_count() or 2
    return list(range(count // 2, count)) if mode() == "day" else list(range(count))


def jobs():
    """Compilers at once. The largest files take over 2 GB each, and a compiler that finds no memory fails."""
    wanted = max(1, len(cores()) * 3 // 4)
    return min(wanted, MEMORY_GB * 2 // 5) if mode() == "day" else wanted


def apply():
    if os.name != "nt":
        os.nice(10)
        if hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(0, cores())
        return

    class Limits(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", ctypes.c_uint32), ("min_set", ctypes.c_size_t),
                    ("max_set", ctypes.c_size_t), ("processes", ctypes.c_uint32), ("affinity", ctypes.c_size_t), ("priority", ctypes.c_uint32),
                    ("scheduling", ctypes.c_uint32), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t),
                    ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = ctypes.c_void_p
    day, limits = mode() == "day", Limits()
    limits.flags = 0x10 | 0x20 | (0x200 if day else 0)  # Processors, priority, memory of all together.
    limits.affinity = sum(1 << core for core in cores())
    limits.priority = IDLE_PRIORITY if day else BELOW_NORMAL_PRIORITY
    limits.job_memory = MEMORY_GB << 30
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) \
            or not kernel.AssignProcessToJobObject(job, ctypes.c_void_p(kernel.GetCurrentProcess())):
        sys.exit(f"The limit on processor and memory use could not be set (error {ctypes.get_last_error()}), so nothing was started.")
