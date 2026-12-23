# Slice from the command line

`orca-slicer.exe --slice N --outputdir DIR PROJECT.3mf` writes `plate_N.gcode` without a window. Print farms and scripts use it, and it is the cheapest way to compare builds.

## Sub-features

- `cli-slice`: one plate of a project.
- `cli-refuse`: a project that cannot be printed ends with an error code and the reason.
- `cli-speed`: time, CPU and memory against the official release.

## How to get to it (user POV)

- A terminal or a script.

## Driving it with app.py

Preconditions: builds and projects as in the [index](./README.md). No window is involved, so the commands are those of `scripts/fast.py`.

- **Real projects:** `python scripts/fast.py check dev -n 1`. Every line ends with `same`, exit code 0.
- **Settings:** `python scripts/fast.py sweep dev`. It ends with `0 different`. Results of the official release are kept, so later runs only slice with the build.
- **Refusal:** the sweep counts projects "refused by both for the same reason".
- **Speed:** `python scripts/fast.py compare dev OTHER bl66 focus5 -n 5` runs two builds in turn.

## Gotchas

- `sweep` lists the settings without any effect on the movements. A setting there was not tested.
- Speeds under the `day` and `night` limits cannot be compared with each other.
- Fuzzy skin is reported as not repeatable, not as same.
