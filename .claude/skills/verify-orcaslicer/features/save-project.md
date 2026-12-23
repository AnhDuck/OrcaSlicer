# Save a project

A changed project gets a `*` in the title and is written back to its 3MF, with parts, settings and pictures of the plates.

## Sub-features

- `save-on-close`: closing asks, "Yes" saves.
- `save-discard-presets`: a second question offers to keep changed presets.
- `save-same`: the file holds the same as one saved by the official release.

## How to get to it (user POV)

- The disk button in the title bar, Ctrl+S, `File > Save Project`.
- `File > Save Project as...`.
- Close the window and answer "Yes".

## Driving it with app.py

Preconditions: `plain-idler.3mf` is open and changed with `enter NAME 0.28 0.24`; the title starts with `*`.

- **Save on closing:** `stop NAME Yes`. It answers "Yes" and "Discard", waits for the end of the program and keeps `saved.3mf` in the evidence folder.
- **Check:** `unzip -p saved.3mf Metadata/project_settings.config | grep '"layer_height"'` gives `0.24`.
- **Compare:** `journey.py PROJECT OFFICIAL FORK --change 0.28 0.24` prints `different: none` for `saved.3mf`.

## Gotchas

- Only `save-on-close` is driven here.
- `Yes` with an unchanged project keeps a copy of the project as it was opened.
- `ended by force` means another question was open: look at `doctor NAME` before `stop`.
