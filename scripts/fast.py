"""The one tool for building and measuring this fork. It starts no shells, and only one job runs at a time.

  fast.py build [TARGET...] [--all]    compile (default: OrcaSlicer), print the errors and the time taken. Refuses to compile
                                       more than 100 files without --all
  fast.py quick                        compile with precompiled headers and put the program into builds/quick: only for trying
                                       and timing an idea, because its exceptions can crash (llvm/llvm-project#53486)
  fast.py deps PACKAGE...              build these dependencies, for those that changed since the ones in FAST_WORK/deps
  fast.py install LABEL                put the compiled program into builds/LABEL. Older builds go, except those in builds/keep.txt
  fast.py check LABEL [-n ROUNDS]      every case against the official release: speed, CPU, memory, same G-code.
                                       By day without the cases marked "night" in cases.json, which resemble others
  fast.py sweep LABEL [NAME...]        several hundred small projects over the settings, against the official release: same G-code
  fast.py repeat LABEL NAME... [-n ROUNDS]    projects of the sweep that the release does not repeat: which results each build gives, how often
  fast.py compare A B [CASE...] [-n ROUNDS]   two builds in turn, so other load on the machine hits both
  fast.py profile CASE [-n RUNS]       sample builds/dev, for stage.py and the like
  fast.py test [CTEST ARGS...]         build and run the unit tests
  fast.py limit day|night              how much of the machine every job may use, see fast_limits.py
  fast.py space                        what each folder in FAST_WORK takes. Every job keeps the total under a limit, see fast_space.py

G-code is deleted once its hash is known. With --keep, check, sweep, repeat and compare leave it in bench/out.

Run a long job as ONE background command and wait for its notification. Do not start a second command to watch it.
The projects, builds and compiler are kept outside the repository, in FAST_WORK (default: the folder that holds the clone).
"""
import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

import fast_limits
import fast_space

REPO = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get("FAST_WORK", REPO.parent))
BENCH = WORK / "bench"
OUT = BENCH / "out"
# Trees on different releases stand side by side, each with its own dependencies, build folder and official results.
TREE = "" if REPO.name == "orca" else f"-{REPO.name}"
BUILD = WORK / f"build{TREE}"
RELEASE = BENCH / f"official-path{TREE}.txt"
# The app and the launcher that loads it.
PROGRAM = ["OrcaSlicer", "OrcaSlicer_app_gui"]
# One hidden console for all the processes of a job.
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SPACE = fast_space.Space(WORK)
keep_gcode = False


class OneJob:
    """Held while a job runs, within the limit on disk space. The system releases it if the job dies.
    uses: folders of FAST_WORK that must stay although they can be made again. Builds named on the command line stay in any case."""

    def __init__(self, *uses):
        self.uses = {*uses, *sys.argv[1:]}

    def __enter__(self):
        OUT.mkdir(parents=True, exist_ok=True)
        self.note = OUT / "job.txt"
        self.file = open(OUT / "job.lock", "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            running = self.note.read_text() if self.note.exists() else "unknown"
            sys.exit(f"fast.py: another job is running ({running}).\n"
                     "Do not start more commands to watch it: end the turn with t3_background_wait on its task id, "
                     "or do work that needs no build. Its completion is announced.")
        try:
            SPACE.room(self.uses, killed=self.note.exists())
        except BaseException:
            self.file.close()
            raise
        self.note.write_text(f"{' '.join(sys.argv[1:])}, process {os.getpid()}, since {time.strftime('%H:%M:%S')}")
        return self

    def __exit__(self, *exc):
        try:
            SPACE.settle()
            self.note.unlink(missing_ok=True)
        finally:
            self.file.close()


# A change to the slicing code alone compiles about a dozen files, one to GCodeWriter.hpp 468.
MOST_FILES = 100

def refuse_shell_wrapper():
    """A shell loop around this tool is how the machine filled up with bash processes."""
    if os.name != "nt" or os.environ.get("CI"):
        return
    scripts = [p.name for p in BENCH.glob("*.sh")]
    if scripts:
        sys.exit(f"fast.py: shell scripts in {BENCH}: {', '.join(scripts)}. Add the job to scripts/fast.py instead and delete them.")


def build(targets, **settings):
    folder = f"build-deps{TREE}" if targets[0] == "deps" else settings.get("BDIR", BUILD.name)
    whole = 2 if targets[0] == "deps" else 8 if folder == BUILD.name else 4
    SPACE.room({folder, f"deps{TREE}", "tools"}, 0 if (WORK / folder).exists() else whole * fast_space.GB)
    log = OUT / "build.txt"
    with open(log, "wb") as file:
        code = subprocess.run([sys.executable, str(BENCH / "build.py"), *targets], stdout=file, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, creationflags=HIDDEN,
                              env={**os.environ, "JOBS": str(fast_limits.jobs()), "SRC": REPO.name, "BDIR": BUILD.name, "DEPS": f"deps{TREE}", **settings}).returncode
    lines = log.read_text(errors="replace").splitlines()
    shown = 0
    for i, line in enumerate(lines):
        if shown < 12 and "ccache" not in line and any(mark in line for mark in ("error:", "error LNK", "lld-link: error")):
            print("\n".join(x[:260] for x in lines[i:i + 5]))
            shown += 1
    print(lines[-1] if lines else "no output", flush=True)
    return code


def refuse_long_build(targets):
    """Editing a header that the whole program includes rebuilds code that has nothing to do with slicing."""
    ninja = WORK / "tools/py/Scripts/ninja.exe"
    if not (ninja.exists() and (BUILD / "build-Release.ninja").exists()):
        return
    plan = subprocess.run([str(ninja), "-C", str(BUILD), "-f", "build-Release.ninja", "-n", *targets], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, creationflags=HIDDEN).stdout
    files = [line for line in plan.splitlines() if "Building C" in line]
    print(f"{len(files)} files to compile", flush=True)
    if len(files) > MOST_FILES:
        window = sum("slic3r_gui" in line for line in files)
        sys.exit(f"fast.py: this would compile {len(files)} files, {window} of them window code, which takes over half an hour by day.\n"
                 "Keep the change out of headers that the whole program includes, such as GCodeWriter.hpp, Extruder.hpp, Point.hpp or\n"
                 "PrintConfig.hpp. If that is impossible, collect such changes for one build at night: fast.py build --all")


def quick():
    folder = WORK / f"build-quick{TREE}"
    settings = {"BDIR": folder.name, "QUICK": "1"}
    code = 0 if (folder / "build.ninja").exists() else build(["configure"], **settings)
    code = code or build(PROGRAM, **settings)
    if code == 0:
        install("quick", folder)
    return code


def official_program():
    return Path(RELEASE.read_text().strip())


def official_build():
    """Names the build of the official release, so that no result of an earlier one counts for it."""
    parts = [official_program().parent / name for name in ("OrcaSlicer.dll", "orca-slicer.exe")]
    return " ".join(f"{part.stat().st_size}-{part.stat().st_mtime_ns}" for part in parts)


def install(label, folder=BUILD):
    target = WORK / "builds" / label
    SPACE.room({"builds", label}, 0 if target.exists() else fast_space.GB)
    if not target.exists():
        shutil.copytree(official_program().parent, target)
    for name in ("OrcaSlicer.dll", "OrcaSlicer.pdb", "orca-slicer.exe"):
        shutil.copy2(folder / "src/Release" / name, target / name)
    SPACE.installed(label)


def cases(names=()):
    known = json.loads((BENCH / "cases.json").read_text())
    unknown = [n for n in names if n not in known]
    if unknown:
        sys.exit(f"fast.py: no such case: {', '.join(unknown)}. Known: {', '.join(known)}")
    return {n: known[n] for n in (names or known)}


def measure(label, name, case):
    sys.path.insert(0, str(BENCH))
    from bench import run
    program = official_program() if label == "official" else WORK / "builds" / label / "orca-slicer.exe"
    return run(program, BENCH / "corpus" / case[0], case[1], OUT / f"tmp-{label}" / name, keep=keep_gcode)


def official(todo):
    """Per case: wall seconds, CPU seconds, memory and G-code hash of the official release, measured once under the present limit."""
    file = OUT / f"official{TREE}{'' if fast_limits.mode() == 'night' else '-day'}.txt"
    rows = {line.split()[0]: line for line in file.read_text().splitlines()} if file.exists() else {}
    build = f"build {official_build()}"
    if rows.get("build") != build:
        rows = {"build": build}
    for name, case in todo.items():
        if name not in rows:
            best = min((measure("official", name, case) for _ in range(2)), key=lambda r: r["wall"])
            rows[name] = f"{name} {best['wall']:.2f} {best['cpu']:.1f} {best['ws']:.0f}MB {best['hash']}"
            file.write_text("\n".join(rows.values()))
    return {r[0]: (float(r[1]), float(r[2]), r[3], r[4].strip("[]'")) for r in map(str.split, rows.values()) if r[0] != "build"}


def check(label, rounds):
    todo = {name: case for name, case in cases().items() if fast_limits.mode() == "night" or "night" not in case}
    reference = official(todo)
    different, gains = [], []
    for name, case in todo.items():
        runs = [measure(label, name, case) for _ in range(rounds)]
        wall, cpu, memory, digest = reference[name]
        now = statistics.median(r["wall"] for r in runs)
        gains.append(wall / now)
        same = all(r["rc"] == 0 and r["hash"] == digest for r in runs)
        if not same:
            different.append(name)
        print(f"{name:13} {wall:6.2f} -> {now:5.2f} s  {wall / now:4.2f}x  cpu {cpu:5.1f} -> {statistics.median(r['cpu'] for r in runs):5.1f}"
              f"  mem {memory} -> {max(r['ws'] for r in runs):.0f}MB  {'same' if same else 'DIFFERENT'}", flush=True)
    # The geometric mean, so that a small plate counts as much as a large one.
    print(f"{len(todo)} cases, {statistics.geometric_mean(gains):.2f}x on average, {min(gains):.2f}x to {max(gains):.2f}x")
    if different:
        print("G-code differs from the official release:", ", ".join(different))
        print(f"To look at it: fast.py compare nightly {label} {different[0]} -n 1 --keep")
    return 1 if different else 0


def refusal(log):
    """The program's last messages above the level of information, without the times, threads and addresses that differ in every run."""
    lines = [re.sub(r"^\[[^\]]*\]\s*\[0x[0-9a-f]+\]\s*", "", x.strip()) for x in log]
    serious = [x for x in lines if x and "found error, exit" not in x and not re.match(r"\[(trace|debug|info)\s*\]", x)]
    return " | ".join(re.sub(r"\b(0x)?[0-9A-Fa-f]{16}\b", "ADDRESS", x) for x in serious[-3:])


def sweep(label, names):
    """Speed does not matter here, so a few slice at once. The official results are kept by the contents of the project."""
    import concurrent.futures
    import fast_sweep
    sys.path.insert(0, str(BENCH))
    from bench import run
    release = official_program()
    known_file = OUT / f"sweep-official{TREE}.json"
    known = json.loads(known_file.read_text()) if known_file.exists() else {}
    build = official_build()
    if known.get("build") != build:
        known = {"build": build}
    moves = {}

    def outcome(program, name, path, kind):
        folder = OUT / "sweep" / kind / name
        result = run(program, path, 1, folder, keep=True)
        log = (folder / "log.txt").read_text(errors="replace").splitlines()
        gcode = folder / "plate_1.gcode"
        if kind == label:
            moves[name] = hashlib.sha256(re.sub(rb"(?m)^;.*$", b"", gcode.read_bytes())).digest() if gcode.exists() else None
        if not keep_gcode:
            shutil.rmtree(folder, ignore_errors=True)
        # A refused project must be refused for the same reason.
        reason = "" if result["rc"] == 0 else refusal(log)
        return [result["rc"], result["hash"], reason]

    def one(project):
        name, changes, path = project
        key = fast_sweep.fingerprint(path)
        if key not in known:
            known[key] = outcome(release, name, path, "official")
        got = outcome(WORK / "builds" / label / "orca-slicer.exe", name, path, label)
        # Fuzzy skin draws new random numbers each time. Only the release itself can tell that a project is of that kind.
        repeats = known[key] == got
        if not repeats:
            fresh = [outcome(release, name, path, "official") for _ in range(3)]
            repeats = fresh[0] == fresh[1] == fresh[2]
            if repeats:
                known[key] = fresh[0]
        return name, changes, known[key], got, repeats

    todo = [p for p in fast_sweep.projects(BENCH / "corpus" / "ota-plain.3mf", OUT / "sweep" / "projects") if not names or p[0] in names]
    same = refused = 0
    different, random_ones = [], []
    with concurrent.futures.ThreadPoolExecutor(max(1, len(fast_limits.cores()) // 3)) as pool:
        for name, changes, expected, got, repeats in pool.map(one, todo):
            if expected == got:
                same += expected[0] == 0
                refused += expected[0] != 0
            elif not repeats and got[0] == 0:
                random_ones.append(name)
            else:
                different.append(name)
                print(f"DIFFERENT {name} {changes}\n   official {expected}\n   {label} {got}", flush=True)
    known_file.write_text(json.dumps(known))

    # A setting that moves nothing tests nothing. Some equal the base project, most would mean that the app ignored the setting.
    plain = {p[0]: moves[p[0]] for p in todo if p[0].startswith("plain-")}
    idle = [n for n, changes, _ in todo if not n.startswith(("plain-", "random-")) and f"plain-{changes['plate']}" in plain
            and moves[n] == plain[f"plain-{changes['plate']}"]]
    print(f"{len(idle)} settings without any effect on the movements: {', '.join(idle)}")
    print(f"{len(todo)} projects: {same} with the same G-code, {refused} refused by both for the same reason, {len(different)} different, "
          f"{len(random_ones)} that the official release does not repeat itself: {', '.join(random_ones)}")
    if different and not keep_gcode:
        print(f"To look at the G-code: fast.py sweep {label} {different[0]} --keep")
    return 1 if different else 0


def repeat(label, names, rounds):
    import collections
    import concurrent.futures
    sys.path.insert(0, str(BENCH))
    from bench import run
    programs = {"official": official_program(), label: WORK / "builds" / label / "orca-slicer.exe"}

    def one(work):
        name, build, i = work
        folder = OUT / "sweep/repeat" / f"{name}-{build}-{i}"
        digest = run(programs[build], OUT / "sweep/projects" / f"{name}.3mf", 1, folder, keep=keep_gcode)["hash"]
        if not keep_gcode:
            shutil.rmtree(folder, ignore_errors=True)
        return name, build, digest

    seen = {(name, build): collections.Counter() for name in names for build in programs}
    with concurrent.futures.ThreadPoolExecutor(max(1, len(fast_limits.cores()) // 3)) as pool:
        for name, build, digest in pool.map(one, [(n, b, i) for n in names for i in range(rounds) for b in programs]):
            seen[name, build][digest] += 1
    for name in names:
        release, ours = seen[name, "official"], seen[name, label]
        print(f"{name:34} official {sorted(release.values(), reverse=True)}  {label} {sorted(ours.values(), reverse=True)}"
              f"  results only {label} gives: {len(set(ours) - set(release))}", flush=True)


def compare(first, second, names, rounds):
    for name, case in cases(names).items():
        runs = {first: [], second: []}
        for _ in range(rounds):
            for label in (first, second):
                runs[label].append(measure(label, name, case))
        for label, results in runs.items():
            print(f"{name:13} {label:8} wall {statistics.median(r['wall'] for r in results):5.2f} (best {min(r['wall'] for r in results):5.2f})"
                  f"  cpu {statistics.median(r['cpu'] for r in results):5.1f}  mem {max(r['ws'] for r in results):5.0f}MB"
                  f"  {sorted({str(r['hash']) for r in results})}", flush=True)


def profile(name, runs):
    cases([name])
    merged = []
    for _ in range(runs):
        subprocess.run([sys.executable, str(BENCH / "prof.py"), "../builds/dev/orca-slicer.exe", name, "../builds/dev"], cwd=BENCH,
                       stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL, check=True, creationflags=HIDDEN)
        merged += json.loads((OUT / "prof" / name / "samples.json").read_text())
    (OUT / f"prof-{name}.json").write_text(json.dumps(merged))
    print(len(merged), "samples in", OUT / f"prof-{name}.json")


def refuse_quick(label):
    if label == "quick":
        sys.exit("fast.py: the quick build is no proof of anything but speed. Use build and install.")


def test(args):
    # Without this, ctest finds no tests and reports success.
    cache = BUILD / "CMakeCache.txt"
    code = 0 if cache.exists() and "BUILD_TESTS:BOOL=ON" in cache.read_text(errors="replace") else build(["configure", "tests"])
    code = code or build(["all"])
    if code:
        return code
    ctest = WORK / "tools/py/Scripts/ctest.exe"
    return subprocess.run([str(ctest), "--test-dir", str(BUILD), "-C", "Release", "--output-on-failure", "--no-tests=error", "-j", str(fast_limits.jobs()), *args],
                          stdin=subprocess.DEVNULL, creationflags=HIDDEN, stdout=sys.stdout, stderr=sys.stderr).returncode


def main():
    global keep_gcode
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("job", choices=["build", "quick", "deps", "install", "check", "sweep", "repeat", "compare", "profile", "test", "limit", "space"])
    parser.add_argument("names", nargs="*")
    parser.add_argument("-n", type=int, default=3)
    parser.add_argument("--all", action="store_true", help="build, however many files that compiles")
    parser.add_argument("--keep", action="store_true", help="leave the G-code in bench/out")
    args, rest = parser.parse_known_args()
    keep_gcode = args.keep
    if args.job != "test":
        if any(x.startswith("-") for x in rest):
            parser.error(f"unknown: {' '.join(rest)}")
        args.names += rest  # argparse leaves names that follow an option here.
        least = {"build": 0, "quick": 0, "space": 0, "compare": 2, "repeat": 2}.get(args.job, 1)
        if len(args.names) < least:
            parser.error(f"{args.job} needs {least} name(s)")
    refuse_shell_wrapper()
    if args.job == "limit":
        if args.names not in (["day"], ["night"]):
            parser.error("limit day, or limit night")
        fast_limits.CHOICE.write_text(args.names[0])
        return 0
    if args.job == "space":
        SPACE.count(everything=True)
        print(f"{SPACE.table()}\n  {SPACE.total() / fast_space.GB:6.1f} GB of {fast_space.LIMIT_GB}")
        return 0
    with OneJob(*([f"build-quick{TREE}"] if args.job == "quick" else [])):
        fast_limits.apply()
        if args.job == "build":
            if not args.all:
                refuse_long_build(args.names or PROGRAM)
            return build(args.names or PROGRAM)
        if args.job == "quick":
            return quick()
        if args.job == "deps":
            return build(["deps", *args.names])
        if args.job == "install":
            if args.names == ["quick"]:
                parser.error("quick is the label of the quick build")
            return install(*args.names)
        if args.job in ("check", "sweep"):
            refuse_quick(args.names[0])
        if args.job == "check":
            return check(*args.names, args.n)
        if args.job == "sweep":
            return sweep(args.names[0], args.names[1:])
        if args.job == "repeat":
            return repeat(args.names[0], args.names[1:], args.n)
        if args.job == "compare":
            return compare(args.names[0], args.names[1], args.names[2:], args.n)
        if args.job == "profile":
            return profile(*args.names, args.n)
        return test(args.names + rest)


if __name__ == "__main__":
    # A crash in a job is reported by its exit code, not by a window that waits for a click.
    if os.name == "nt":
        ctypes.windll.kernel32.SetErrorMode(0x8003)
    sys.exit(main())
