"""How much disk space the tools of this fork may use: LIMIT_GB for everything in FAST_WORK together.

fast.py asks before a job, before a build or install inside it, and after it. Over the limit, what can be made again is deleted:
generated G-code, then build folders of side jobs, then installed builds that are neither among the newest nor named in
builds/keep.txt (one label per line). If that is not enough, the job is refused.

The size of each folder is remembered, and only those that a job writes to are counted again. All are counted once a day, after a job
that was killed, and when the disk lost more space than the known folders explain. Links are neither followed nor deleted.
"""
import json
import os
import shutil
import stat
import sys
import time
from pathlib import Path

GB = 10 ** 9
# In December 2026: compilers 5, compiler cache 5, build folder 7.3, dependencies 0.9, checkouts 1.1, official program 0.8,
# four installed builds 3.7, projects and results 1. The rest is for one side build, such as the 4 GB with address checks.
LIMIT_GB = 30
NEWEST_BUILDS = 3
KEPT_BUILDS = {"dev"}  # fast.py profile uses it.
SIDE_BUILDS = ("build-asan", "build-quick", "build-deps")
UNEXPLAINED_GB = 5
OLD = ".old-"  # In front of the name of a folder that is being deleted.


def is_link(info):
    """Also for the junctions of Windows, which Python does not count as symbolic links."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def folders(parent):
    return [e for e in os.scandir(parent) if not is_link(e.stat(follow_symlinks=False)) and e.is_dir()] if parent.is_dir() else []


def linked(work, name):
    """Whether a link on the way to this folder of work leads elsewhere, where nothing is ours to delete."""
    return any(path.exists() and is_link(path.lstat()) for path in (work / name, *(work / name).parents) if path.is_relative_to(work) and path != work)


def files(folder):
    todo = [folder]
    while todo:
        try:
            entries = list(os.scandir(todo.pop()))
        except OSError:
            continue
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if is_link(info):
                continue
            if stat.S_ISDIR(info.st_mode):
                todo.append(entry.path)
            else:
                yield entry.path, info


def measure(folder):
    """Bytes, and when something in it was last written."""
    size, newest = 0, 0
    for _, info in files(folder):
        size, newest = size + info.st_size, max(newest, info.st_mtime)
    return [size, newest]


def delete(folder):
    """Whole or not at all: a folder in use cannot be renamed."""
    folder = Path(folder)
    if is_link(folder.lstat()):
        return False
    doomed = folder if folder.name.startswith(OLD) else folder.with_name(OLD + folder.name)
    try:
        if doomed != folder:
            folder.rename(doomed)
    except OSError:
        return False
    shutil.rmtree(doomed, ignore_errors=True)
    return not doomed.exists()


class Space:
    def __init__(self, work, limit=LIMIT_GB * GB):
        self.work, self.limit, self.touched = Path(work), limit, set()
        self.memory = self.work / "bench/out/space.json"
        # Elsewhere, such as on GitHub's computers, the folder around the clone is not ours to count or to delete from.
        self.active = (self.work / "bench/build.py").exists()

    def total(self):
        return sum(size for size, _ in self.sizes.values())

    def count(self, names=(), everything=False):
        try:
            known = json.loads(self.memory.read_text())
        except (OSError, ValueError):
            known = {"counted": 0, "free": 0, "sizes": {}}
        present = {e.name for e in folders(self.work)}
        before = sum(size for size, _ in known["sizes"].values())
        everything = everything or not 0 <= time.time() - known["counted"] < 24 * 3600
        self.sizes = {n: s for n, s in known["sizes"].items() if n in present and n not in names and not everything}
        self.sizes.update({n: measure(self.work / n) for n in present - set(self.sizes)})
        free = shutil.disk_usage(self.work).free
        if not everything and known["free"] - free - (self.total() - before) > UNEXPLAINED_GB * GB:
            self.sizes, everything = {n: measure(self.work / n) for n in present}, True
        self.counted = time.time() if everything else known["counted"]
        self.remember()

    def remember(self):
        self.memory.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.memory.with_suffix(".new")
        fresh.write_text(json.dumps({"counted": self.counted, "free": shutil.disk_usage(self.work).free, "sizes": self.sizes}))
        fresh.replace(self.memory)

    def old_builds(self, needed=()):
        """The installed builds that may go, oldest first."""
        def compiled(entry):
            program = Path(entry.path, "OrcaSlicer.dll")
            return (program if program.exists() else Path(entry.path)).stat().st_mtime

        keep = self.work / "builds/keep.txt"
        named = {line.split("#")[0].strip() for line in keep.read_text().splitlines()} if keep.exists() else set()
        builds = [] if linked(self.work, "builds") else sorted(folders(self.work / "builds"), key=compiled, reverse=True)
        whole = [e.name for e in builds if not e.name.startswith(OLD)]
        safe = KEPT_BUILDS | named | set(needed) | set(whole[:NEWEST_BUILDS])
        return [Path(e.path) for e in reversed(builds) if e.name not in safe]

    def can_go(self):
        """What can be made again, the cheapest kind first, the oldest of each kind first."""
        gcode = [] if linked(self.work, "bench/out") else [(info.st_mtime, path) for path, info in files(self.work / "bench/out") if path.endswith(".gcode")]
        yield from (Path(path) for _, path in sorted(gcode))
        side = [n for n in self.sizes if n.startswith((*SIDE_BUILDS, OLD)) and n not in self.touched]
        yield from (self.work / n for n in sorted(side, key=lambda n: self.sizes[n][1]))
        yield from self.old_builds(self.touched)

    def drop(self, path):
        top = path.relative_to(self.work).parts[0]
        size = measure(path)[0] if path.is_dir() else path.stat().st_size
        try:
            gone = delete(path) if path.is_dir() else path.unlink() is None
        except OSError:
            gone = False
        if gone:
            self.sizes[top][0] -= size
            if path.parent == self.work:
                del self.sizes[top]
        return size if gone else 0

    def tidy(self, needs=0):
        """Deletes until there is room, and says what."""
        gone = {}
        if self.total() + needs > self.limit:
            for path in self.can_go():
                size = self.drop(path)
                what = "generated G-code" if path.suffix == ".gcode" else path.relative_to(self.work).as_posix()
                if size:
                    gone[what] = gone.get(what, 0) + size
                if self.total() + needs <= self.limit:
                    break
            self.remember()
        for what, size in gone.items():
            print(f"over {self.limit / GB:.0f} GB, so deleted: {what}, {size / GB:.1f} GB", flush=True)
        return self.total() + needs <= self.limit

    def room(self, writes=(), needs=0, killed=False):
        """Before using these folders of FAST_WORK, or builds with one of these labels: they stay. needs: bytes this adds at most."""
        if not self.active:
            return
        self.touched |= set(writes)
        self.count({"bench", *self.touched}, killed)
        if not self.tidy(needs):
            sys.exit(self.refusal(needs))

    def settle(self):
        """After a job: counts what it wrote. Reports instead of refusing, because the work is done."""
        if self.active:
            self.count({"bench", *self.touched})
            if not self.tidy():
                print(self.refusal(), flush=True)

    def installed(self, label):
        """Only the newest builds stay, whether there is room or not."""
        if self.active:
            for path in self.old_builds({label}):
                print(f"{'deleted the old' if delete(path) else 'could not delete, in use:'} build {path.name.removeprefix(OLD)}", flush=True)

    def table(self):
        rows = sorted(self.sizes.items(), key=lambda row: -row[1][0])
        return "\n".join(f"  {size / GB:6.1f} GB  {name:22} last written {time.strftime('%Y-%m-%d %H:%M', time.localtime(newest))}"
                         for name, (size, newest) in rows if size > self.limit / 300)

    def refusal(self, needs=0):
        more = f" and the job needs up to {needs / GB:.1f} GB more" if needs else ""
        return (f"fast.py: {self.work} holds {self.total() / GB:.1f} GB{more}. The limit is {self.limit / GB:.0f} GB, and nothing starts above it.\n"
                f"{self.table()}\n"
                "What can be made again is already deleted. Now, in this order:\n"
                "  1. Take labels that nobody compares with any more out of builds/keep.txt. The next job deletes those builds.\n"
                "  2. Delete folders that belong to an earlier release or a finished experiment: old build*, deps* and checkouts. First look for\n"
                "     links in them, search the build-* and deps-* that stay for their path, and for checkouts ask git worktree list.\n"
                "     Then: fast.py space\n"
                "  3. Do not raise LIMIT_GB in fast_space.py yourself. That is for the owner of the computer to decide.")
