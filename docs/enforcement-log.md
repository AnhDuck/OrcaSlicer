# Enforcement log

What keeps agents from repeating a mistake in this fork. Read it before changing one of these guards. An enforced rule fails by itself, so it is not repeated in `AGENTS.md`.

| Mistake | Seen | Enforced by |
| --- | --- | --- |
| Shell scripts wrapped around the build and the benchmarks, each adding two or more bash processes | `b.sh`, `ab.sh`, `check.sh`, `inst.sh`, `prof3.sh`, `get.sh`, `logged.sh` | They are deleted. `scripts/fast.py` is the one way to build and measure. It starts no shell, and it refuses to run while a `.sh` file is in the benchmark folder. |
| A second build or benchmark started beside a running one, which slows both and spoils the timings | Benchmarks during builds, two builds at once | `scripts/fast.py` holds a lock for the length of a job. Its error names the running job. |
| A console window process for every compiler | About 40 during a build | `scripts/fast.py` gives a job one hidden console. |
| A shell that only waits for a build by reading its log | Loops around `sleep` and `tail` | Not enforceable in the repository: it runs no code of ours. A Claude Code hook could refuse it, but would itself start two bash processes for every command. The lock's error and the docstring of `scripts/fast.py` name `t3_background_wait` instead. |
| Builds and benchmarks that take the whole machine from whoever works at it | 14 compilers at once, about 1 GB each | `scripts/fast_limits.py` puts every job, with all it starts, into a Windows job object: half the cores, lowest priority, 10 GB. The system enforces it. If it cannot be set, nothing starts. |
| A test project whose setting the app ignored, counted as "same G-code" | 140 of 404 projects of the sweep | `fast_sweep.py` lists each changed setting in `different_settings_to_system`, and `fast.py sweep` prints the settings that changed no movement. |
| Names after an option dropped, so that a job did nothing and reported success | `fast.py repeat dev -n 8 NAME` | `fast.py` takes them in, and refuses too few names and unknown options. |
| A faster search or sum that picks another of several equally good results, called equal because the test data had no such ties or none at the scale of a print | Walls on a grid printed in another order (`KDTreeIndirect::closest_point`), found by none of 13 plates and 404 projects | The sweep has plates of equal parts at equal distances (`pillars`, `copies`), `fast.py check` slices everyday models with presets of several vendors, and `test_kdtree.cpp` compares both searches at the scale of a print. |
| A speed change in a header that the whole program includes, so that 35 minutes go into compiling window code | 478 files for a few lines in `GCodeWriter.hpp` and `Extruder.hpp` | `fast.py build` counts the files first and refuses more than 100 without `--all`. |
| A test window that comes up over the program someone is working in | Several times in a day, once per check | `app.py` starts the app on a hidden Windows desktop and refuses to run without one. Sending the window to the bottom was not enough: the app raises itself while it loads. |
