---
name: verify-orcaslicer
description: Drive the real OrcaSlicer desktop window (and its command line) on Windows the way a user does, and compare a build of this fork with the official release - open a project, slice, preview, export G-code, change a setting, save. Use after any change that can alter slicing, project files, presets or the GUI, and before calling a build free of regressions.
---

# Verify OrcaSlicer

The main surface is the wxWidgets window of `orca-slicer.exe`. The same program slices from the command line. Run everything from the root of the clone with `python`; the helpers need nothing but its standard library.

`A` below stands for `.claude/skills/verify-orcaslicer`. `FAST_WORK` is the folder that holds the clone unless the environment says otherwise. It has `builds/LABEL/orca-slicer.exe` (put there by `python scripts/fast.py install LABEL`) and `bench/official-path.txt` (the path of the official release).

## Launch

```bash
python A/app.py launch NAME ../builds/dev/orca-slicer.exe [PROJECT.3mf]
```

- `NAME` is yours to choose, one per window. The data folder is new, already past the setup wizard (Bambu Lab P1S 0.4, Bambu PLA Basic), and in stealth mode, so nothing goes to a network or an account.
- It returns when the window is built and answers, or a question waits, and prints `pid`, `window_id`, `title`, open `dialogs` and the evidence folder. Allow 5 to 15 s.
- The project is copied first. The app writes next to the project it has open.
- Several names can run side by side. Never drive a window that `doctor` does not know: the user may have OrcaSlicer open with real printers in it.

## Doctor

```bash
python A/app.py doctor NAME
```

Good: exit code 0, `alive` and `answers` true. `build` is the hash of `OrcaSlicer.dll`; compare it with `sha256sum` of the build you mean to test. `other_windows` lists open questions, which explain most clicks that do nothing.

## Drive

```bash
python A/app.py controls NAME                    # what can be clicked now, by text, on or off
python A/app.py click NAME "Slice plate"         # waits until the control is on, then clicks it
python A/app.py click NAME "<Print plate"        # the arrow left of that button, which opens its menu
python A/app.py wait NAME "Slice plate" off 60   # on, off or gone
python A/app.py enter NAME 0.28 0.24             # types into the field that shows 0.28
python A/app.py save NAME C:/path/out.gcode      # fills in the open file dialog
python A/app.py shot NAME file.png [WINDOW]      # the window; its 3D view is grey in the picture
python A/app.py view NAME file.png               # the 3D view or the preview with its legend, drawn by the app for this
```

The mouse and key messages go to the control itself, and the windows are on a hidden desktop, so the user sees nothing of them and keeps mouse, keyboard and focus. Other tools can't see these windows either: use `shot` and `view`. A control behind an open question counts as off, as it is for a user. The 3D view, the preview legend and the notifications are drawn on one canvas: they have no controls, check them in the picture.

The whole session in one command, in one program or in two with everything compared:

```bash
python A/journey.py PROJECT.3mf OFFICIAL.exe ../builds/dev/orca-slicer.exe --change 0.28 0.24
```

It takes about a minute and reports G-code, pictures (pixel by pixel) and the files inside the saved project. Exit code 1 means a difference in G-code or project.

Without a window:

```bash
python scripts/fast.py check dev -n 1    # 13 real projects: same G-code, speed, CPU, memory
python scripts/fast.py sweep dev         # 400 small projects over the settings: same G-code
```

Pick the cheapest one that can fail for your change: one `sweep dev NAME...` while working, `journey.py` for GUI, project files and presets, the full `sweep` and `check` once at the end.

## Evidence

`FAST_WORK/verify/evidence/NAME/`: pictures, exported G-code and `saved.3mf`. `journey.py` uses the names `first` and `second` and empties them when it starts.

- Reach the state through the window, with the clicks above, not by editing the data folder.
- Keep a picture of the state before and after the action, and the file the action wrote.
- A project is only saved if the file exists and holds the change; "Exported successfully" on the screen is not enough.
- State which build (`doctor`) and which entry points were driven, and which were not.

## Cleanup

```bash
python A/app.py stop NAME [Yes|No]
```

It closes the window like a user, answers the question about saving (`Yes` keeps the result as `saved.3mf` in the evidence), ends only the process that `launch` started, and deletes the data folder. The evidence stays. Run it after a failed attempt too. Never end OrcaSlicer by its process name.

## Helpers

- `app.py`: one window. `journey.py`: a session over it. Both print their usage with no arguments or `-h`.
- `scripts/fast.py`: builds, speed and G-code. One job at a time; run a long one as one background command and do not watch it with a second.
- `scripts/fast_limits.py`: every program started by these tools is held to half the cores, lowest priority and 10 GB until `python scripts/fast.py limit night`.

What to verify, feature by feature: [features/README.md](features/README.md).
