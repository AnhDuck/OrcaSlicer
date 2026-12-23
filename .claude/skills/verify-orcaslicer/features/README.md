# OrcaSlicer verification map

This directory is the maintained source for verifying what a user of OrcaSlicer sees. Read this index before driving the app, then use the matching feature file as the recipe.

## Baseline preconditions

- Windows, a build in `FAST_WORK/builds/dev`, the path of the official release in `FAST_WORK/bench/official-path.txt`.
- Projects: `python scripts/fast.py sweep dev plain-idler` writes all generated projects to `FAST_WORK/bench/out/sweep/projects`. `plain-idler.3mf` is one part, 0.28 mm layers, two filaments, changed start G-code.
- `python A/app.py launch NAME PROGRAM PROJECT`, then `doctor NAME` with exit code 0. `A` is `.claude/skills/verify-orcaslicer`.
- Never drive a window that this run did not start.

## Driving conventions

- Start each recipe from a new `launch`.
- Name controls by their visible text, in English. Run `controls NAME` when a click finds nothing.
- Give the window title as the last argument when the same text can be in two windows: `click NAME OK warnings`.
- Wait for a state (`wait NAME TEXT on`), never for a time.

## Proof and skip reporting

- Capture the action and the resulting state: picture before, picture after, and the file that was written.
- For "no regression", run the same steps in the official release and compare. A picture that looks right proves nothing about the G-code.
- Record the feature, the entry point and the `build` from `doctor`.
- Report an entry point that was not driven as not verified, with the reason. Another entry point does not stand in for it.

## Feature entry contract

Each feature file starts with an H1 title and one paragraph on what the user sees, followed by exactly four H2 sections: `Sub-features`, `How to get to it (user POV)`, `Driving it with app.py`, `Gotchas`. The driving section starts with `Preconditions:` and pairs each action with its command and the result to observe. No implementation details.

## Features

- [Open a project](./open-project.md): the project, its settings and the questions about it.
- [Slice and preview](./slice-preview.md): slicing the plate, the preview and its figures, slicing again after a change.
- [Export G-code](./export-gcode.md): the file a printer gets.
- [Save a project](./save-project.md): the file the user keeps.
- [Slice from the command line](./command-line.md): the same result without a window.
